# src/quantforge/agent/facts.py
"""
The facts about each paper account, worked out by code from its ledger.

Everything the daily note and the chat say about numbers comes from here, so a
number in a note can always be traced to a saved record. Nothing in this module
calls a model.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

from quantforge.agent.settings import AccountSettings, load_settings
from quantforge.backtesting import paper
from quantforge.backtesting.data.store import DatasetError, list_datasets, load_dataset


@dataclass(frozen=True)
class ExamConfig:
    benchmark_prefix: str
    benchmark_series: str
    benchmark_label: str
    checkpoint_months: list[int]
    verdict_months: int

    @classmethod
    def load(cls, config_dir: Path) -> "ExamConfig":
        raw = json.loads((config_dir / "paper_exam.json").read_text(encoding="utf-8"))
        return cls(raw["benchmark"]["dataset_prefix"], raw["benchmark"]["series"], raw["benchmark"]["label"],
                   list(raw["checkpoint_months"]), int(raw["verdict_checkpoint_months"]))


def _add_months(day: date, months: int) -> date:
    total = day.year * 12 + day.month - 1 + months
    year, month = divmod(total, 12)
    return date(year, month + 1, min(day.day, 28))


def benchmark_return(data_dir: Path, exam: ExamConfig, start: date, through: date) -> tuple[float | None, str]:
    """The benchmark's return from `start` to `through`, and a note on where it came from."""
    ids = sorted(m.dataset_id for m in list_datasets(data_dir) if m.dataset_id.startswith(exam.benchmark_prefix))
    if not ids:
        return None, "no benchmark data saved"
    try:
        levels = load_dataset(data_dir, ids[-1]).frame[exam.benchmark_series].dropna()
    except (DatasetError, KeyError) as error:
        return None, f"benchmark unreadable: {error}"
    first, last = levels[:pd.Timestamp(start)], levels[:pd.Timestamp(through)]
    if first.empty or last.empty:
        return None, "benchmark does not cover these dates"
    note = ids[-1] if last.index[-1].date() >= through else f"{ids[-1]} (ends {last.index[-1].date()})"
    return float(last.iloc[-1] / first.iloc[-1] - 1), note


def review_months(definition: Path) -> list[int]:
    """The calendar months in which the account's strategy reviews, read from its rules file(s)."""
    raw = json.loads(definition.read_text(encoding="utf-8"))
    parts = ([json.loads(Path(c["rules_file"]).read_text(encoding="utf-8")) for c in raw["components"]]
             if "components" in raw else [raw])
    return sorted({m for part in parts for m in part.get("schedule", {}).get("trade_months", [])})


def _next_review(months: list[int], last_trading_day, today: date) -> str | None:
    for ahead in range(0, 14):
        year, month = divmod(today.year * 12 + today.month - 1 + ahead, 12)
        month += 1
        if month in months:
            day, certain = last_trading_day(year, month)
            if day >= today:
                return f"{day}" + ("" if certain else " (a guess: holidays not published)")
    return None


def _missing_trading_days(through: date, today: date, calendar) -> int:
    """Trading days after the last recorded day and before today that the account has not seen."""
    count, day = 0, through + timedelta(days=1)
    while day < today:
        known = calendar.is_trading_day(day) if calendar is not None else None
        count += (day.weekday() < 5) if known is None else bool(known)
        day += timedelta(days=1)
    return count


def account_facts(
    accounts_dir: Path, account_id: str, alert_defaults: dict[str, float], *, today: date,
    data_dir: Path, exam: ExamConfig, calendar=None, root: Path = Path("."),
) -> dict:
    folder, account = paper.load_account(accounts_dir, account_id)
    ledger = paper.load_ledger(folder)
    settings: AccountSettings = load_settings(accounts_dir, account_id, alert_defaults)
    values = pd.DataFrame(ledger["values"])
    facts: dict = {"account": account_id, "simulated": True, "start": str(account.start),
                   "starting_capital": account.starting_capital, "as_of": ledger["through"],
                   "frozen": settings.frozen, "frozen_reason": settings.frozen_reason,
                   "settings_version": settings.version, "alert_limits": settings.alerts}
    history = folder / "settings_history.jsonl"
    facts["settings_changes"] = len(history.read_text().splitlines()) if history.is_file() else 0
    through = date.fromisoformat(ledger["through"]) if ledger["through"] else None
    facts["stale_days"] = _missing_trading_days(through, today, calendar) if through else None
    if values.empty:
        facts["value"] = account.starting_capital
        facts["status"] = "no days recorded yet"
        return facts
    equity = values.set_index("date").equity.astype(float)
    last = values.iloc[-1]
    holdings = sorted(ledger["holdings"], key=lambda h: -h["value"])
    total = float(last["equity"])
    facts.update({
        "value": round(total, 2), "cash": round(float(last["cash"]), 2),
        "return_since_start_pct": round((total / account.starting_capital - 1) * 100, 2),
        "peak_value": round(float(equity.max()), 2),
        "drawdown_from_peak_pct": round(float((1 - equity.iloc[-1] / equity.max()) * 100), 2),
        "worst_drawdown_pct": round(float((1 - equity / equity.cummax()).max() * 100), 2),
        "holdings": len(holdings),
        "largest": [{"asset": h["asset"], "weight_pct": round(h["value"] / total * 100, 2)} for h in holdings[:5]],
        "cash_share_pct": round(float(last["cash"]) / total * 100, 2),
        "fills_total": len(ledger["fills"]),
        "costs_paid": round(sum(f["cost"] for f in ledger["fills"]), 2),
        "fills_on_last_day": [
            {"asset": f["asset"], "units": f["units"], "price": round(f["price"], 2), "reason": f["reason"]}
            for f in ledger["fills"] if f["date"] == ledger["through"]][:10],
        "notes": ledger["notes"],
    })
    waiting = [n for n in ledger["notes"] if re.search(r"\d+ orders wait", n)]
    facts["orders_waiting"] = int(re.search(r"(\d+) orders wait", waiting[0])[1]) if waiting else 0
    benchmark, source = benchmark_return(data_dir, exam, account.start, through)
    facts["benchmark_label"], facts["benchmark_source"] = exam.benchmark_label, source
    if benchmark is not None:
        facts["benchmark_return_since_start_pct"] = round(benchmark * 100, 2)
        facts["gap_to_benchmark_pct"] = round(facts["return_since_start_pct"] - benchmark * 100, 2)
    start = account.start
    facts["exam_day"] = (today - start).days
    facts["exam_checkpoints"] = {f"{m}_months": str(_add_months(start, m)) for m in exam.checkpoint_months}
    facts["exam_verdict_checkpoint"] = str(_add_months(start, exam.verdict_months))
    if calendar is not None:
        facts["next_review"] = _next_review(review_months(Path(account.definition)), calendar.last_trading_day, today)
    # alerts
    breaches = []
    limits = settings.alerts
    if facts["drawdown_from_peak_pct"] > limits.get("drawdown_warn_pct", 1e9):
        breaches.append({"alert": "drawdown_warn_pct", "value": facts["drawdown_from_peak_pct"],
                         "limit": limits["drawdown_warn_pct"]})
    if holdings and facts["largest"][0]["weight_pct"] > limits.get("single_stock_weight_warn_pct", 1e9):
        breaches.append({"alert": "single_stock_weight_warn_pct", "value": facts["largest"][0]["weight_pct"],
                         "limit": limits["single_stock_weight_warn_pct"]})
    if holdings and facts["cash_share_pct"] > limits.get("cash_share_warn_pct", 1e9):
        breaches.append({"alert": "cash_share_warn_pct", "value": facts["cash_share_pct"],
                         "limit": limits["cash_share_warn_pct"]})
    if facts["stale_days"] is not None and facts["stale_days"] > limits.get("stale_days", 1e9):
        breaches.append({"alert": "stale_days", "value": facts["stale_days"], "limit": limits["stale_days"]})
    facts["alerts_breached"] = breaches
    return facts
