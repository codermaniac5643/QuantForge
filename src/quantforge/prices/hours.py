# src/quantforge/prices/hours.py
"""When the feed should be connected: NSE trading days, from connect_from to close_at (IST)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from quantforge.prices.config import Session


class MarketClock:
    """
    `is_trading_day` comes from QuantForge's holiday calendar (True/False, or None when
    the year's holidays are not published; then weekdays count as trading days).
    """

    def __init__(self, session: Session, is_trading_day: Callable[[date], bool | None],
                 now: Callable[[], datetime] | None = None) -> None:
        self._session = session
        self._zone = ZoneInfo(session.timezone)
        self._is_trading_day = is_trading_day
        self._now = now or (lambda: datetime.now(self._zone))

    def now(self) -> datetime:
        return self._now().astimezone(self._zone)

    def trading_day(self, day: date) -> bool:
        known = self._is_trading_day(day)
        return known if known is not None else day.weekday() < 5

    def in_session(self) -> bool:
        now = self.now()
        return self.trading_day(now.date()) and self._session.connect_from <= now.time() <= self._session.close_at

    def finished_for_today(self) -> bool:
        """No session is left today: a weekend or holiday, or the close has passed."""
        now = self.now()
        return not self.trading_day(now.date()) or now.time() > self._session.close_at

    def next_start(self) -> datetime:
        now = self.now()
        for offset in range(0, 15):
            day = now.date() + timedelta(days=offset)
            start = datetime.combine(day, self._session.connect_from, tzinfo=self._zone)
            if self.trading_day(day) and start > now:
                return start
        return now + timedelta(hours=1)

    def seconds_to_next_start(self) -> float:
        return max(1.0, (self.next_start() - self.now()).total_seconds())

    def describe(self) -> str:
        now = self.now()
        if not self.trading_day(now.date()):
            return "closed today (weekend or holiday)"
        if self.in_session():
            return "open (the feed runs 09:00 to 15:30)"
        return "closed for now" + ("" if now.time() < self._session.connect_from else " (after the close)")
