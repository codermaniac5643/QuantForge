"""What a person decided about each part a paper did not give

Revision ID: 011
Revises: 010
Create Date: 2026-12-13 00:00:00
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "011"
down_revision: Union[str, None] = "010"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "spec_gap_choices",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("strategy_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("strategy_specifications.id", ondelete="CASCADE"), nullable=False),
        sa.Column("pillar", sa.String(40), nullable=False),
        sa.Column("choice", sa.String(10), nullable=False),
        sa.Column("variant_strategy_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("note", sa.Text, nullable=True),
        sa.Column("chosen_by", sa.String(255), nullable=False),
        sa.Column("chosen_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("strategy_id", "pillar", name="uq_spec_gap_choice_strategy_pillar"),
    )
    op.create_index("ix_spec_gap_choices_strategy_id", "spec_gap_choices", ["strategy_id"])


def downgrade() -> None:
    op.drop_index("ix_spec_gap_choices_strategy_id", table_name="spec_gap_choices")
    op.drop_table("spec_gap_choices")
