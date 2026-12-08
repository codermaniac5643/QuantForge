# src/quantforge/agent/tools.py
"""
The tools the agent can call. Each has a typed argument model and a handler.

A handler runs only after the policy engine has allowed the call. None of them
can place an order or change a strategy's rules: they read the accounts, change
operating settings, or record a proposal for the owner.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from quantforge.agent import settings as account_settings
from quantforge.backtesting import paper


@dataclass
class ToolContext:
    accounts_dir: Path
    config_dir: Path
    alert_defaults: dict[str, float]
    actor: str
    now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)
    # needed only by the daily note
    llm: object | None = None                 # an AgentLLM, or None to write facts only
    note_settings: object | None = None       # AgentNoteConfig
    data_dir: Path | None = None
    calendar: object | None = None


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NoArgs(_Args):
    pass


class AccountArgs(_Args):
    account: str = Field(min_length=1)


class AlertArgs(_Args):
    account: str = Field(min_length=1)
    name: str
    value: float
    reason: str = ""


class FreezeArgs(_Args):
    account: str = Field(min_length=1)
    reason: str = Field(min_length=1)


class NoteArgs(_Args):
    with_model: bool = True


class ProposalArgs(_Args):
    account: str = Field(min_length=1)
    summary: str = Field(min_length=1)
    details: str = ""


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    args_model: type[BaseModel]
    handler: Callable[[ToolContext, BaseModel], dict]


def _account_folder(ctx: ToolContext, account: str) -> Path:
    folder = ctx.accounts_dir / account
    if not (folder / "account.json").is_file():
        raise ValueError(f"no paper account {account!r}")
    return folder


def list_accounts(ctx: ToolContext, args: NoArgs) -> dict:
    out = []
    for folder in sorted(p for p in ctx.accounts_dir.iterdir() if (p / "account.json").is_file()):
        ledger = paper.load_ledger(folder)
        out.append({"account": folder.name, "through": ledger["through"],
                    "frozen": account_settings.load_settings(ctx.accounts_dir, folder.name, ctx.alert_defaults).frozen})
    return {"accounts": out}


def read_account_status(ctx: ToolContext, args: AccountArgs) -> dict:
    folder = _account_folder(ctx, args.account)
    account = paper.PaperAccount.model_validate_json((folder / "account.json").read_text(encoding="utf-8"))
    ledger = paper.load_ledger(folder)
    settings = account_settings.load_settings(ctx.accounts_dir, args.account, ctx.alert_defaults)
    last = ledger["values"][-1] if ledger["values"] else None
    holdings = sorted(ledger["holdings"], key=lambda h: -h["value"])
    return {
        "account": args.account, "simulated": True, "through": ledger["through"],
        "starting_capital": account.starting_capital, "start": str(account.start),
        "value": last["equity"] if last else None, "cash": last["cash"] if last else None,
        "return_since_start": (last["equity"] / account.starting_capital - 1) if last else None,
        "holdings": len(holdings), "largest": [{"asset": h["asset"], "value": h["value"]} for h in holdings[:5]],
        "fills": len(ledger["fills"]), "notes": ledger["notes"],
        "frozen": settings.frozen, "alerts": settings.alerts,
    }


def read_spend(ctx: ToolContext, args: NoArgs) -> dict:
    from quantforge.config.loader import load_agents_llm_config
    from quantforge.llm.daily_budget import DailySpendGuard

    config = load_agents_llm_config(ctx.config_dir)
    today = DailySpendGuard(config, ctx.config_dir.parent / config.spend_log).today()
    return {"day": str(today.day), "spent_usd": today.spent_usd, "calls": today.calls,
            "limit_usd": today.limit_usd, "remaining_usd": today.remaining_usd, "model": config.provider.model,
            "enabled": config.enabled}


def set_alert_threshold(ctx: ToolContext, args: AlertArgs) -> dict:
    def mutate(s: account_settings.AccountSettings) -> str:
        before = s.alerts.get(args.name)
        s.alerts[args.name] = args.value
        return f"{args.name}: {before} -> {args.value}"
    updated = account_settings.change_settings(
        ctx.accounts_dir, args.account, ctx.alert_defaults, by=ctx.actor, tool="set_alert_threshold",
        reason=args.reason, mutate=mutate, now=ctx.now())
    return {"account": args.account, "alerts": updated.alerts, "settings_version": updated.version}


def freeze_account(ctx: ToolContext, args: FreezeArgs) -> dict:
    def mutate(s: account_settings.AccountSettings) -> str:
        s.frozen, s.frozen_reason = True, args.reason
        return "frozen"
    updated = account_settings.change_settings(
        ctx.accounts_dir, args.account, ctx.alert_defaults, by=ctx.actor, tool="freeze_account",
        reason=args.reason, mutate=mutate, now=ctx.now())
    return {"account": args.account, "frozen": True, "settings_version": updated.version}


def unfreeze_account(ctx: ToolContext, args: FreezeArgs) -> dict:
    def mutate(s: account_settings.AccountSettings) -> str:
        s.frozen, s.frozen_reason = False, None
        return "unfrozen"
    updated = account_settings.change_settings(
        ctx.accounts_dir, args.account, ctx.alert_defaults, by=ctx.actor, tool="unfreeze_account",
        reason=args.reason, mutate=mutate, now=ctx.now())
    return {"account": args.account, "frozen": False, "settings_version": updated.version}


def propose_change(ctx: ToolContext, args: ProposalArgs) -> dict:
    """Record a proposal for the owner. Nothing is applied."""
    folder = _account_folder(ctx, args.account)
    entry = {"id": str(uuid.uuid4()), "at": ctx.now().isoformat(), "by": ctx.actor,
             "summary": args.summary, "details": args.details, "status": "open"}
    with open(folder / "proposals.jsonl", "a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, sort_keys=True) + "\n")
    return {"proposal_id": entry["id"], "applied": False}


def write_daily_note(ctx: ToolContext, args: NoteArgs) -> dict:
    from quantforge.agent.facts import ExamConfig
    from quantforge.agent.note import write_note

    if ctx.note_settings is None or ctx.data_dir is None:
        raise ValueError("the daily note is not set up in this runtime")
    result = write_note(
        accounts_dir=ctx.accounts_dir, project_root=ctx.config_dir.parent, folder=ctx.note_settings.folder,
        alert_defaults=ctx.alert_defaults, today=ctx.now().astimezone().date(), data_dir=ctx.data_dir,
        exam=ExamConfig.load(ctx.config_dir), calendar=ctx.calendar, llm=ctx.llm,
        model_text=bool(args.with_model and ctx.note_settings.model_text), max_words=ctx.note_settings.max_words)
    return {"path": str(result.path), "model_paragraph": result.model_text_used, "status": result.status,
            "model_spend_usd": round(result.spent_usd, 6)}


def build_tools() -> dict[str, Tool]:
    tools = [
        Tool("list_accounts", "List the paper accounts and whether each is frozen.", NoArgs, list_accounts),
        Tool("read_account_status", "One account's value, cash, holdings and settings.", AccountArgs,
             read_account_status),
        Tool("read_spend", "What the agent's language model has cost today.", NoArgs, read_spend),
        Tool("set_alert_threshold", "Change one alert threshold of one account.", AlertArgs, set_alert_threshold),
        Tool("freeze_account", "Stop advancing an account until it is unfrozen.", FreezeArgs, freeze_account),
        Tool("unfreeze_account", "Resume advancing a frozen account.", FreezeArgs, unfreeze_account),
        Tool("write_daily_note", "Write today's note: facts for every account, plus a short paragraph from the model.",
             NoteArgs, write_daily_note),
        Tool("propose_change", "Record a proposed change for the owner to consider. Applies nothing.",
             ProposalArgs, propose_change),
    ]
    return {t.name: t for t in tools}
