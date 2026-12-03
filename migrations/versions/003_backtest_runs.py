# migrations/versions/003_backtest_runs.py
"""Add backtest_runs table

Revision ID: 003
Revises: 002
Create Date: 2026-12-03 00:00:00
"""

from typing import Sequence, Union

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID
from alembic import op

revision: str = "003"
down_revision: Union[str, None] = "002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "backtest_runs",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "strategy_id",
            UUID(as_uuid=True),
            sa.ForeignKey("strategy_specifications.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("variant", sa.String(100), nullable=False, server_default="base"),
        sa.Column("contract_id", sa.String(100), nullable=False),
        sa.Column("contract_version", sa.Integer, nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("status", sa.String(40), nullable=False),
        sa.Column("metrics", sa.JSON, nullable=True),
        sa.Column("results_path", sa.Text, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_backtest_runs_strategy_id", "backtest_runs", ["strategy_id"])
    op.create_index("ix_backtest_runs_fingerprint", "backtest_runs", ["fingerprint"])


def downgrade() -> None:
    op.drop_table("backtest_runs")
