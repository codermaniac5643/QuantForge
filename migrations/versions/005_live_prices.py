# migrations/versions/005_live_prices.py
"""Add the latest-price table for the live feed

Revision ID: 005
Revises: 004
Create Date: 2026-12-09 00:00:00
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "005"
down_revision: Union[str, None] = "004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "live_prices",
        sa.Column("instrument_key", sa.String(100), primary_key=True),
        sa.Column("symbol", sa.String(100), nullable=False),
        sa.Column("ltp", sa.Float, nullable=False),
        sa.Column("prev_close", sa.Float, nullable=True),
        sa.Column("traded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_live_prices_symbol", "live_prices", ["symbol"])


def downgrade() -> None:
    op.drop_index("ix_live_prices_symbol", table_name="live_prices")
    op.drop_table("live_prices")
