# src/quantforge/database/repositories/prices.py
"""Repository for the latest live prices. The caller manages the session."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from quantforge.database.models.prices import LivePriceRecord


class LivePriceRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def upsert_many(self, rows: list[dict]) -> int:
        """rows: instrument_key, symbol, ltp, prev_close, traded_at, updated_at. Newest wins."""
        if not rows:
            return 0
        statement = insert(LivePriceRecord).values(rows)
        statement = statement.on_conflict_do_update(
            index_elements=[LivePriceRecord.instrument_key],
            set_={c: statement.excluded[c] for c in ("symbol", "ltp", "prev_close", "traded_at", "updated_at")},
            where=LivePriceRecord.updated_at <= statement.excluded.updated_at)
        self.session.execute(statement)
        self.session.flush()
        return len(rows)

    def all(self) -> list[LivePriceRecord]:
        return list(self.session.scalars(select(LivePriceRecord).order_by(LivePriceRecord.symbol)))

    def get(self, instrument_key: str) -> LivePriceRecord | None:
        return self.session.get(LivePriceRecord, instrument_key)

    def newest_update(self) -> datetime | None:
        rows = self.all()
        return max((r.updated_at for r in rows), default=None)
