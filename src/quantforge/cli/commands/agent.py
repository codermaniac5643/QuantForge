# src/quantforge/cli/commands/agent.py
"""
quantforge agent policy|call|approvals|approve|reject|audit

The policy-gated tool runtime for the paper-bot agent. Every call is judged by
config/agent_policy.json and leaves a row in the audit log in Postgres.
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path

import click

from quantforge.agent.audit import AuditError
from quantforge.agent.policy import PolicyEngine, load_policy
from quantforge.agent.runtime import AgentRuntime
from quantforge.agent.sinks import PostgresSink
from quantforge.agent.tools import ToolContext, build_tools

_CONFIG = Path("config")
_POLICY = _CONFIG / "agent_policy.json"


def _agents_config():
    from quantforge.config.loader import load_agents_llm_config

    try:
        return load_agents_llm_config(_CONFIG)
    except (OSError, ValueError) as error:
        raise click.ClickException(f"config/llm.json: {error}") from error


def _model_problem(config) -> str | None:
    """Why the agent's model cannot be used right now, or None."""
    from quantforge.config.settings import settings

    if not config.enabled:
        return "the agent's model is switched off (config/llm.json, agents.enabled is false)"
    if config.provider.name == "openai" and not getattr(settings, "openai_api_key", None):
        return "no OpenAI key: add OPENAI_API_KEY to your .env file"
    return None


def _runtime(with_model: bool = False, root: Path | None = None, owner=None) -> AgentRuntime:
    """The agent's tools. `root`/`owner` give a web user their own folder and their own audit rows."""
    from quantforge.backtesting.data.calendar import Calendar, CalendarSettings
    from quantforge.llm.daily_budget import AgentLLM

    try:
        policy, digest = load_policy(_POLICY)
    except (OSError, ValueError) as error:
        raise click.ClickException(f"{_POLICY}: {error}") from error
    backtest = json.loads((_CONFIG / "backtest.json").read_text(encoding="utf-8"))
    config = _agents_config()
    base = root or Path.cwd()
    data_dir = Path(backtest["paths"]["data_dir"])
    llm = None
    if with_model and _model_problem(config) is None:
        llm = AgentLLM.from_config(config, base)
    context = ToolContext(
        accounts_dir=base / backtest["paper"]["accounts_dir"], config_dir=_CONFIG,
        alert_defaults=policy.alert_defaults, actor="", llm=llm, note_settings=config.daily_note,
        data_dir=data_dir, calendar=Calendar.load(data_dir, CalendarSettings(**backtest["calendar"])))
    return AgentRuntime(PolicyEngine(policy, digest), build_tools(), PostgresSink(owner), context)


def _uuid(text: str) -> uuid.UUID:
    try:
        return uuid.UUID(text)
    except ValueError as error:
        raise click.BadParameter(f"{text!r} is not an approval id") from error


@click.group("agent")
def agent_group() -> None:
    """The agent's policy-gated tools, approvals and audit log."""
    import logging

    from quantforge.database.connection import engine

    # The engine echoes every SQL statement in development; that drowns every agent command.
    engine.echo = False
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)


@agent_group.command("policy")
def policy_cmd() -> None:
    """Check the policy file and show what it allows."""
    try:
        policy, digest = load_policy(_POLICY)
    except (OSError, ValueError) as error:
        raise click.ClickException(f"{_POLICY}: {error}") from error
    click.echo(f"policy v{policy.version}, hash {digest[:12]}, {'ON' if policy.enabled else 'OFF'}, "
               f"day resets in {policy.timezone}")
    click.echo(f"roles: {', '.join(policy.roles)}; calls a day: {policy.limits.max_calls_per_day}")
    click.echo("\nnever, whatever else is written or approved:")
    for name, why in policy.never.items():
        click.echo(f"  {name}: {why}")
    click.echo("\ntools (anything not listed is denied):")
    for name, rule in policy.tools.items():
        effect = rule.effect if isinstance(rule.effect, str) else ", ".join(f"{r}: {e}" for r, e in rule.effect.items())
        click.echo(f"  {name}: {effect}; roles {rule.roles}; accounts {rule.accounts}"
                   + (f"; at most {rule.max_per_day} a day" if rule.max_per_day else ""))
    unbuilt = sorted(set(policy.tools) - set(build_tools()))
    if unbuilt:
        click.echo(f"\nlisted but not implemented (calls are refused): {', '.join(unbuilt)}")


@agent_group.command("call")
@click.argument("tool")
@click.option("--args", "arguments", default="{}", help="Arguments as JSON.")
@click.option("--role", type=click.Choice(["agent", "owner"]), default="owner", show_default=True)
@click.option("--actor", default=None, help="Who is calling. Defaults to the role.")
@click.option("--reason", default="")
def call_cmd(tool: str, arguments: str, role: str, actor: str | None, reason: str) -> None:
    """Call a tool through the policy."""
    try:
        parsed = json.loads(arguments)
    except ValueError as error:
        raise click.BadParameter(f"--args is not valid JSON: {error}") from error
    if not isinstance(parsed, dict):
        raise click.BadParameter("--args must be a JSON object")
    result = _runtime().call(role, actor or role, tool, parsed, reason)
    click.echo(f"{result.decision.upper()}: {result.outcome} - {result.reason}")
    if result.approval_id:
        click.echo(f"waiting for the owner: quantforge agent approve {result.approval_id} --by <your name>")
    if result.result is not None:
        click.echo(json.dumps(result.result, indent=2, default=str))
    if result.outcome in ("denied", "failed"):
        raise SystemExit(1)


@agent_group.command("approvals")
def approvals_cmd() -> None:
    """Requests waiting for the owner."""
    waiting = PostgresSink().pending()
    if not waiting:
        click.echo("nothing is waiting")
    for a in waiting:
        click.echo(f"{a.id}  {a.tool} {a.account or ''} asked by {a.requested_by} ({a.requested_role}) "
                   f"at {a.requested_at:%Y-%m-%d %H:%M}, expires {a.expires_at:%Y-%m-%d %H:%M}\n"
                   f"    arguments {json.dumps(a.arguments)}\n    why: {a.reason}")


@agent_group.command("approve")
@click.argument("approval_id")
@click.option("--by", required=True, help="Your name.")
@click.option("--note", default="")
def approve_cmd(approval_id: str, by: str, note: str) -> None:
    """Approve a waiting request. It runs once, after the policy is checked again."""
    try:
        result = _runtime().approve(_uuid(approval_id), by, note)
    except AuditError as error:
        raise click.ClickException(str(error)) from error
    click.echo(f"{result.outcome}")
    click.echo(json.dumps(result.result, indent=2, default=str))


@agent_group.command("reject")
@click.argument("approval_id")
@click.option("--by", required=True, help="Your name.")
@click.option("--note", default="")
def reject_cmd(approval_id: str, by: str, note: str) -> None:
    """Reject a waiting request."""
    try:
        _runtime().reject(_uuid(approval_id), by, note)
    except AuditError as error:
        raise click.ClickException(str(error)) from error
    click.echo("rejected")


@agent_group.command("audit")
@click.option("--limit", default=20, show_default=True)
@click.option("--tool", default=None)
def audit_cmd(limit: int, tool: str | None) -> None:
    """The latest audit rows, newest first."""
    for row in PostgresSink().entries(limit, tool):
        click.echo(f"{row.at:%Y-%m-%d %H:%M:%S}  {row.event:8} {row.role:5} {row.actor:12} {row.tool} "
                   f"{row.account or '-':16} {row.decision:16} {row.outcome:18} {row.reason}")


@agent_group.command("note")
@click.option("--no-model", is_flag=True, help="Facts only: no model call, no cost.")
@click.option("--by", default="owner", show_default=True)
def note_cmd(no_model: bool, by: str) -> None:
    """Write today's note: facts for every account, plus a short paragraph from the model."""
    result = _runtime(with_model=not no_model).call("owner", by, "write_daily_note", {"with_model": not no_model})
    if result.outcome != "executed":
        raise click.ClickException(f"{result.outcome}: {result.reason}" + (f" {result.result}" if result.result else ""))
    click.echo(f"{result.result['status']}; model spend ${result.result['model_spend_usd']:.6f}")
    click.echo(f"written to {result.result['path']}")
    click.echo(Path(result.result["path"]).read_text(encoding="utf-8"))


_HELP = """/approvals          requests waiting for you
/approve <id>       approve one (you, not the model, decide)
/reject <id>        reject one
/note               write today's note (facts only, no model cost)
/spend              what the model has cost today
/help  /quit"""


@agent_group.command("chat")
@click.option("--by", required=True, help="Your name; it is recorded when you approve or reject.")
def chat_cmd(by: str) -> None:
    """Talk to the agent. Slash commands work even when the model is off."""
    from quantforge.agent.chat import ChatSession
    from quantforge.agent.facts import ExamConfig, account_facts

    config = _agents_config()
    problem = _model_problem(config)
    runtime = _runtime(with_model=True)
    llm = runtime.context.llm
    context = runtime.context
    exam = ExamConfig.load(_CONFIG)

    def facts() -> list[dict]:
        from datetime import date

        ids = sorted(p.name for p in context.accounts_dir.iterdir() if (p / "account.json").is_file())
        return [account_facts(context.accounts_dir, a, context.alert_defaults, today=date.today(),
                              data_dir=context.data_dir, exam=exam, calendar=context.calendar) for a in ids]

    session = (ChatSession(runtime, llm, config.chat, facts, Path.cwd() / config.chat.transcript_dir)
               if llm is not None else None)
    click.echo("QuantForge agent chat. All money is simulated. The agent never trades.")
    click.echo(f"Model: {config.provider.model}" + (f" ({problem}; slash commands only)" if problem else ""))
    click.echo(_HELP)
    try:
        _chat_loop(session, runtime, by, problem)
    finally:
        if session is not None:
            session.close()


def _chat_loop(session, runtime, by: str, problem) -> None:
    while True:
        try:
            text = click.prompt("\nyou", prompt_suffix="> ").strip()
        except (EOFError, click.Abort):
            break
        if not text:
            continue
        if text in ("/quit", "/exit"):
            break
        if text == "/help":
            click.echo(_HELP)
        elif text == "/approvals":
            approvals_cmd.callback()
        elif text.startswith(("/approve ", "/reject ")):
            word, _, ident = text.partition(" ")
            try:
                if word == "/approve":
                    done = runtime.approve(_uuid(ident.strip()), by)
                    click.echo(f"{done.outcome}: {json.dumps(done.result, default=str)}")
                else:
                    runtime.reject(_uuid(ident.strip()), by)
                    click.echo("rejected")
            except (AuditError, click.BadParameter) as error:
                click.echo(f"not done: {error}")
        elif text == "/note":
            outcome = _runtime(with_model=False).call("owner", by, "write_daily_note", {"with_model": False})
            click.echo(outcome.result["path"] if outcome.result else f"{outcome.outcome}: {outcome.reason}")
        elif text == "/spend":
            outcome = runtime.call("owner", by, "read_spend", {})
            click.echo(json.dumps(outcome.result, indent=2))
        elif text.startswith("/"):
            click.echo("unknown command; /help lists them")
        elif session is None:
            click.echo(f"The model is not available: {problem}. Use the slash commands.")
        else:
            turn = session.say(text)
            click.echo(f"\nagent> {turn.reply}")
            for call in turn.calls:
                click.echo(f"  [{call.decision}/{call.outcome}] {call.reason}"
                           + (f"  (approval {call.approval_id})" if call.approval_id else ""))
            for note in turn.notes:
                click.echo(f"  note: {note}")
