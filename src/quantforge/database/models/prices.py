# src/quantforge/database/models/prices.py
"""The latest price seen for each instrument. One row each, replaced as new ticks arrive."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import DateTime, Float, String
from sqlalchemy.orm import Mapped, mapped_column

from quantforge.database.base import Base


def _now() -> datetime:
    return datetime.now(timezone.utc)


class LivePriceRecord(Base):
    __tablename__ = "live_prices"

    instrument_key: Mapped[str] = mapped_column(String(100), primary_key=True)
    symbol: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    ltp: Mapped[float] = mapped_column(Float, nullable=False)
    prev_close: Mapped[float | None] = mapped_column(Float, nullable=True)
    traded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, nullable=False)
