# src/quantforge/backtesting/paper.py
"""
Paper trading: a simulated account with a record that only grows. No code here
or anywhere it calls can send an order to a broker.

The trades come from the same engines as the backtest, run up to a given day.
Each advance checks that everything already recorded is still what the engine
says, then adds what is new. If history has changed (revised data, a late
corporate action notice, an edited rule), nothing is written and a person has
to look.

    <accounts_dir>/<account_id>/account.json   fixed when the account is opened
    <accounts_dir>/<account_id>/ledger.json    fills, daily values, holdings
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Literal

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field

from quantforge.backtesting.data.nse import _write_atomic
from quantforge.backtesting.experiment import _canonical

_FILL = ("date", "asset", "units", "price", "cost", "reason")
_VALUE = ("date", "equity", "cash", "costs")
_HOLDING = ("asset", "units", "price", "value")
_CLOSE = 1e-6          # numbers closer than this (relative) are the same


class PaperError(ValueError):
    """The account cannot do this."""


class PaperAccount(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_id: str = Field(pattern=r"^[a-z0-9_]+$")
    kind: Literal["contract", "ranking"]
    definition: str                    # contract or ranking rules file
    experiment: str                    # settings file; its dates and capital are replaced
    cost_profile: str                  # chosen when the account is opened
    start: date
    starting_capital: float = Field(gt=0)
    rules_hash: str                    # rules, settings and costs must not change
    opened_at: str


@dataclass
class Snapshot:
    """What an engine says happened from the account's start to one day."""
    fills: pd.DataFrame                # date, asset, units, price, cost, reason
    values: pd.DataFrame               # indexed by date: equity, cash, costs
    holdings: pd.DataFrame             # asset, units, price, value
    notes: list[str] = field(default_factory=list)
    # Orders decided at a review and not filled yet: [{"asset", "target_value"}], target 0 = sell all.
    waiting: list[dict] = field(default_factory=list)
    decided: str | None = None         # the review day those orders were decided on


Source = Callable[[date], Snapshot]


def rules_hash(definition: dict, settings: dict, costs: dict) -> str:
    kept = {k: v for k, v in settings.items()
            if k not in ("experiment_id", "start", "end", "cost_profile", "starting_capital")}
    return hashlib.sha256(_canonical(
        {"definition": definition, "settings": kept, "costs": costs}).encode("utf-8")).hexdigest()


def _records(snapshot: Snapshot) -> dict[str, list[dict]]:
    def plain(frame: pd.DataFrame, columns: tuple[str, ...]) -> list[dict]:
        out = []
        for row in frame[list(columns)].to_dict("records"):
            out.append({k: str(pd.Timestamp(v).date()) if k == "date"
                        else v if isinstance(v, str) else float(v) for k, v in row.items()})
        return out

    values = snapshot.values.rename_axis("date").reset_index()
    return {
        "fills": sorted(plain(snapshot.fills, _FILL), key=lambda f: (f["date"], f["asset"], f["units"])),
        "values": plain(values, _VALUE),
        "holdings": plain(snapshot.holdings, _HOLDING),
    }


def _same(a: dict, b: dict) -> bool:
    return a.keys() == b.keys() and all(
        math.isclose(a[k], b[k], rel_tol=_CLOSE, abs_tol=_CLOSE) if isinstance(a[k], float) else a[k] == b[k]
        for k in a)


def difference(recorded: list[dict], now: list[dict]) -> str | None:
    """The first way two record lists disagree."""
    for old, new in zip(recorded, now):
        if not _same(old, new):
            return f"recorded {old}, now {new}"
    if len(recorded) != len(now):
        longer = recorded if len(recorded) > len(now) else now
        side = "only in the record" if longer is recorded else "new in the past"
        return f"{side}: {longer[min(len(recorded), len(now))]}"
    return None


def open_account(accounts_dir: Path, account: PaperAccount) -> Path:
    folder = accounts_dir / account.account_id
    if (folder / "account.json").exists():
        raise PaperError(f"account {account.account_id!r} already exists; its record is never overwritten")
    _write_atomic(folder / "account.json", account.model_dump_json(indent=2).encode("utf-8"))
    return folder


def load_account(accounts_dir: Path, account_id: str) -> tuple[Path, PaperAccount]:
    folder = accounts_dir / account_id
    if not (folder / "account.json").is_file():
        raise PaperError(f"no paper account {account_id!r} in {accounts_dir}")
    return folder, PaperAccount.model_validate_json((folder / "account.json").read_text(encoding="utf-8"))


def load_ledger(folder: Path) -> dict:
    path = folder / "ledger.json"
    if not path.is_file():
        return {"through": None, "fills": [], "values": [], "holdings": [], "notes": []}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError as error:
        raise PaperError(f"{path} is damaged; it is not rebuilt silently") from error


def advance(folder: Path, source: Source, through: date, now: datetime | None = None) -> dict:
    """Bring the record up to `through`. Returns the fills and days added."""
    ledger = load_ledger(folder)
    done = ledger["through"]
    if done and through < date.fromisoformat(done):
        raise PaperError(f"the account is already recorded through {done}")
    snapshot = source(through)
    current = _records(snapshot)
    added: dict[str, list[dict]] = {}
    for key in ("fills", "values"):
        past = [r for r in current[key] if done and r["date"] <= done]
        found = difference(ledger[key], past)
        if found:
            raise PaperError(f"history changed in {key}; nothing was written: {found}")
        added[key] = [r for r in current[key] if not done or r["date"] > done]
        if any(r["date"] > str(through) for r in added[key]):
            raise PaperError(f"the engine returned {key} after {through}")
    updated = {
        "through": str(through),
        "updated_at": (now or datetime.now(timezone.utc)).isoformat(),
        "fills": ledger["fills"] + added["fills"],
        "values": ledger["values"] + added["values"],
        "holdings": current["holdings"],
        "notes": snapshot.notes,
        # Replaced on every run, like holdings: what the owner approves or rejects on the Review page.
        "waiting": {"decided": snapshot.decided, "orders": snapshot.waiting} if snapshot.waiting else None,
    }
    _write_atomic(folder / "ledger.json", json.dumps(updated, indent=1).encode("utf-8"))
    return added


def replay(folder: Path, source: Source, days: Iterable[date],
           progress: Callable[[str], None] = lambda m: None) -> int:
    """Advance one day at a time, as the bot would have. Returns the days stepped."""
    done = load_ledger(folder)["through"]
    count = 0
    for day in days:
        if done and day <= date.fromisoformat(done):
            continue
        added = advance(folder, source, day)
        count += 1
        if added["fills"]:
            progress(f"{day}: {len(added['fills'])} fills")
    return count


def compare(folder: Path, snapshot: Snapshot) -> list[str]:
    """How the record differs from a backtest of the same days. Empty: they match."""
    ledger = load_ledger(folder)
    current = _records(snapshot)
    out = []
    for key in ("fills", "values", "holdings"):
        found = difference(ledger[key], current[key])
        if found:
            out.append(f"{key}: {found}")
    return out
