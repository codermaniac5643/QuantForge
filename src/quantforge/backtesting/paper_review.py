# src/quantforge/backtesting/paper_review.py
"""
The review-day gate. A review decides a list of orders that fill at the next trading
day's open. `paper update` records them only after the owner has approved the list.

    <account folder>/reviews.json     every decision, oldest first; entries are only added

Approve: the account advances and the engine's fills are recorded as computed.
Reject:  the caller freezes the account (an audited owner tool call). The ledger must always
         match the engine, so a rejection cannot drop single orders: it stops the account.
Late:    a decision made at or after the fill day's open (09:15 IST) is marked late, because
         by then the opening prices could be seen.

Only a person decides: the web page (signed in) or the command line. The agent has no tool
that reaches this module.
"""

from __future__ import annotations

import json
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

from quantforge.backtesting.data.nse import _write_atomic

IST = ZoneInfo("Asia/Kolkata")
MARKET_OPEN = time(9, 15)
FILE = "reviews.json"


class ReviewError(ValueError):
    """The decision cannot be recorded."""


def decisions(folder: Path) -> list[dict]:
    path = folder / FILE
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as error:
        raise ReviewError(f"{path} is damaged; it is not rebuilt silently") from error
    if not isinstance(data, list):
        raise ReviewError(f"{path} is damaged")
    return data


def decision_for(folder: Path, decided: str) -> dict | None:
    return next((d for d in decisions(folder) if d.get("decided") == decided), None)


def fill_day(decided: str, calendar=None) -> date:
    """The next trading day after the review (the day the orders fill at the open)."""
    day = date.fromisoformat(decided) + timedelta(days=1)
    for _ in range(15):
        known = calendar.is_trading_day(day) if calendar is not None else None
        if (day.weekday() < 5) if known is None else bool(known):
            return day
        day += timedelta(days=1)
    return day


def deadline(decided: str, calendar=None) -> datetime:
    return datetime.combine(fill_day(decided, calendar), MARKET_OPEN, tzinfo=IST)


def orders(ledger: dict) -> list[dict]:
    """The waiting list with what is held now: action buy, sell, add, trim or keep."""
    waiting = ledger.get("waiting") or {}
    held = {h["asset"]: h for h in ledger.get("holdings", [])}
    out = []
    for order in waiting.get("orders", []):
        holding = held.get(order["asset"])
        now = float(holding["value"]) if holding else 0.0
        target = float(order["target_value"])
        if target == 0:
            action = "sell"
        elif now == 0:
            action = "buy"
        elif abs(target - now) <= 0.005 * max(target, now):
            action = "keep"
        else:
            action = "add" if target > now else "trim"
        out.append({"asset": order["asset"], "action": action, "held_value": round(now, 2),
                    "target_value": round(target, 2), "change": round(target - now, 2),
                    "held_units": float(holding["units"]) if holding else 0.0,
                    "last_price": float(holding["price"]) if holding else None})
    order_rank = {"sell": 0, "trim": 1, "buy": 2, "add": 3, "keep": 4}
    return sorted(out, key=lambda o: (order_rank[o["action"]], o["asset"]))


def pending(folder: Path, ledger: dict) -> dict | None:
    """The review list that waits for a decision, or None (nothing waiting, or already decided)."""
    waiting = ledger.get("waiting") or {}
    decided = waiting.get("decided")
    if not decided or not waiting.get("orders"):
        return None
    if decision_for(folder, decided):
        return None
    return {"decided": decided, "through": ledger.get("through"), "orders": orders(ledger)}


def decide(folder: Path, ledger: dict, decided: str, decision: Literal["approved", "rejected"], by: str,
           note: str = "", calendar=None, now: datetime | None = None) -> dict:
    """Record one decision for the review list of `decided`. Refuses a second decision."""
    if decision not in ("approved", "rejected"):
        raise ReviewError("the decision is approved or rejected")
    if not by or by.strip().lower() == "agent":
        raise ReviewError("only a person decides a review list")
    waiting = ledger.get("waiting") or {}
    if waiting.get("decided") != decided or not waiting.get("orders"):
        raise ReviewError(f"there is no waiting review list for {decided}")
    if decision == "rejected" and not note.strip():
        raise ReviewError("say why the list is rejected")
    past = decisions(folder)
    if any(d.get("decided") == decided for d in past):
        raise ReviewError(f"the review list of {decided} was already decided")
    at = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    limit = deadline(decided, calendar)
    entry = {"decided": decided, "decision": decision, "by": by, "at": at.isoformat(), "note": note.strip()[:500],
             "orders": len(waiting["orders"]), "fill_day": str(limit.date()),
             "late": at >= limit.astimezone(timezone.utc)}
    _write_atomic(folder / FILE, json.dumps(past + [entry], indent=1).encode("utf-8"))
    return entry
