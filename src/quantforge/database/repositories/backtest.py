# src/quantforge/database/repositories/backtest.py
"""Repository for backtest_runs. The caller manages the session."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from quantforge.database.models.backtest import BacktestRunRecord

RUN_STATUSES = ("RUNNING", "BACKTESTED", "FAILED", "RUINED")


class BacktestRunRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def create(self, record: BacktestRunRecord) -> BacktestRunRecord:
        self._known(record.status)
        self.session.add(record)
        self.session.flush()
        return record

    def finish(self, run_id: UUID, status: str, metrics: dict | None = None) -> BacktestRunRecord:
        """Close a running run. A finished run never changes."""
        self._known(status)
        record = self.get(run_id)
        if record is None:
            raise ValueError(f"backtest run {run_id} not found")
        if record.status != "RUNNING":
            raise ValueError(f"backtest run {run_id} is already {record.status}")
        record.status, record.metrics = status, metrics
        self.session.flush()
        return record

    def get(self, run_id: UUID) -> BacktestRunRecord | None:
        return self.session.get(BacktestRunRecord, run_id)

    def list_for_strategy(self, strategy_id: UUID) -> list[BacktestRunRecord]:
        query = (select(BacktestRunRecord)
                 .where(BacktestRunRecord.strategy_id == strategy_id)
                 .order_by(BacktestRunRecord.created_at))
        return list(self.session.scalars(query))

    @staticmethod
    def _known(status: str) -> None:
        if status not in RUN_STATUSES:
            raise ValueError(f"unknown run status {status!r}")
