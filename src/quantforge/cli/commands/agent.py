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


def _runtime() -> AgentRuntime:
    try:
        policy, digest = load_policy(_POLICY)
    except (OSError, ValueError) as error:
        raise click.ClickException(f"{_POLICY}: {error}") from error
    backtest = json.loads((_CONFIG / "backtest.json").read_text(encoding="utf-8"))
    context = ToolContext(accounts_dir=Path(backtest["paper"]["accounts_dir"]), config_dir=_CONFIG,
                          alert_defaults=policy.alert_defaults, actor="")
    return AgentRuntime(PolicyEngine(policy, digest), build_tools(), PostgresSink(), context)


def _uuid(text: str) -> uuid.UUID:
    try:
        return uuid.UUID(text)
    except ValueError as error:
        raise click.BadParameter(f"{text!r} is not an approval id") from error


@click.group("agent")
def agent_group() -> None:
    """The agent's policy-gated tools, approvals and audit log."""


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
