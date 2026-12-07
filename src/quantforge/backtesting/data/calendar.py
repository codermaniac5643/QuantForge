# src/quantforge/backtesting/data/calendar.py
"""
NSE's trading calendar, from the holiday list Upstox publishes without a login.

    <data_dir>/<folder>/holidays.json    every holiday entry seen so far, by date

The list covers the current year only, and entries are kept from earlier fetches.
A year counts as known only when enough entries exist for it; in any other year
nothing is assumed, and callers are told so. Weekends are not trading days unless
an entry says the exchange is open (a special session).
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd

from quantforge.backtesting.data.nse import Getter, _write_atomic
from quantforge.backtesting.data.store import DatasetError


@dataclass(frozen=True)
class CalendarSettings:
    """From the `calendar` block of config/backtest.json."""

    url: str
    exchange: str
    folder: str
    min_entries_per_year: int       # fewer than this and the year is treated as unpublished
    attempts: int
    retry_wait_seconds: float


def parse(body: bytes) -> list[dict]:
    try:
        data = json.loads(body.decode("utf-8"))["data"]
        entries = [{"date": str(e["date"]), "type": str(e["holiday_type"]),
                    "closed": [str(x) for x in e["closed_exchanges"]],
                    "open": [str(x["exchange"]) for x in e["open_exchanges"]],
                    "description": str(e.get("description", ""))} for e in data]
        for entry in entries:
            date.fromisoformat(entry["date"])
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise DatasetError(f"the holiday list could not be read ({error})") from error
    if not entries:
        raise DatasetError("the holiday list is empty")
    return entries


def _path(data_dir: Path, settings: CalendarSettings) -> Path:
    return data_dir / settings.folder / "holidays.json"


def fetch(data_dir: Path, settings: CalendarSettings, get: Getter,
          sleep: Callable[[float], None] = time.sleep, now: datetime | None = None) -> dict:
    """Fetch the list and merge it into what was saved. Safe to run again."""
    wait, problem = settings.retry_wait_seconds, ""
    entries = None
    for attempt in range(settings.attempts):
        if attempt:
            sleep(wait)
            wait *= 2
        try:
            status, body = get(settings.url)
            if status != 200:
                problem = f"HTTP {status}"
                if status in (401, 403):
                    break
                continue
            entries = parse(body)
            break
        except Exception as error:      # network trouble or an unreadable list: try again
            problem = str(error) or type(error).__name__
    if entries is None:
        raise DatasetError(f"holiday list not fetched: {problem}")
    path = _path(data_dir, settings)
    saved = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {"entries": {}}
    merged = dict(saved["entries"])
    merged.update({e["date"]: e for e in entries})
    record = {"fetched_at": (now or datetime.now(timezone.utc)).isoformat(), "entries": merged}
    _write_atomic(path, json.dumps(record, indent=1, sort_keys=True).encode("utf-8"))
    return record


class Calendar:
    def __init__(self, entries: dict[str, dict], settings: CalendarSettings) -> None:
        self.exchange = settings.exchange
        self._entries = entries
        counts: dict[int, int] = {}
        for key in entries:
            counts[int(key[:4])] = counts.get(int(key[:4]), 0) + 1
        self.known_years = {y for y, n in counts.items() if n >= settings.min_entries_per_year}

    @classmethod
    def load(cls, data_dir: Path, settings: CalendarSettings) -> "Calendar | None":
        path = _path(data_dir, settings)
        if not path.is_file():
            return None
        return cls(json.loads(path.read_text(encoding="utf-8"))["entries"], settings)

    def is_trading_day(self, day: date) -> bool | None:
        """None: the year's holidays are not published, so nothing is known."""
        if day.year not in self.known_years:
            return None
        entry = self._entries.get(day.isoformat())
        if day.weekday() >= 5:
            return bool(entry and self.exchange in entry["open"])
        return not (entry and self.exchange in entry["closed"])

    def last_trading_day(self, year: int, month: int) -> tuple[date, bool]:
        """The month's last trading day, and whether the calendar is sure of it."""
        day = (date(year + (month == 12), month % 12 + 1, 1)) - timedelta(days=1)
        certain = year in self.known_years
        while True:
            known = self.is_trading_day(day)
            if (known is None and day.weekday() < 5) or known:
                return day, certain
            day -= timedelta(days=1)

    def last_day_of(self, month: pd.Period) -> pd.Timestamp | None:
        """For the review code: the month's last trading day, only when sure."""
        found, certain = self.last_trading_day(month.year, month.month)
        return pd.Timestamp(found) if certain else None

    def next_trading_day(self, day: date) -> tuple[date, bool]:
        step, certain = day + timedelta(days=1), day.year in self.known_years
        for _ in range(15):
            known = self.is_trading_day(step)
            certain = certain and known is not None
            if (known is None and step.weekday() < 5) or known:
                return step, certain
            step += timedelta(days=1)
        raise DatasetError(f"no trading day within 15 days after {day}")

    def disagreements(self, trading_days: set[date], year: int, up_to: date) -> list[str]:
        """Days in a year where the calendar and the daily price files differ."""
        if year not in self.known_years:
            return [f"{year}: no holidays published"]
        out, day = [], date(year, 1, 1)
        while day <= min(up_to, date(year, 12, 31)):
            says, has = self.is_trading_day(day), day in trading_days
            if says != has:
                out.append(f"{day}: calendar says {'open' if says else 'closed'}, "
                           f"files {'exist' if has else 'are missing'}")
            day += timedelta(days=1)
        return out
