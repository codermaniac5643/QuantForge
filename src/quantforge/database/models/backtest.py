# src/quantforge/database/models/backtest.py
"""SQLAlchemy model for the backtest_runs table — Milestone 19."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from quantforge.database.base import Base
from quantforge.database.models.strategy import StrategyRecord  # noqa: F401 — FK target


class BacktestRunRecord(Base):
    """One backtest run. Trades, equity and reports live in files at results_path."""

    __tablename__ = "backtest_runs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    strategy_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("strategy_specifications.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    variant: Mapped[str] = mapped_column(String(100), nullable=False, default="base")
    contract_id: Mapped[str] = mapped_column(String(100), nullable=False)
    contract_version: Mapped[int] = mapped_column(Integer, nullable=False)
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(40), nullable=False)
    metrics: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    results_path: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False,
    )
