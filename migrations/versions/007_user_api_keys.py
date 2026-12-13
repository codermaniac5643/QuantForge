"""Each person's own provider keys, stored encrypted

Revision ID: 007
Revises: 006
Create Date: 2026-12-13 00:00:00
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision: str = "007"
down_revision: Union[str, None] = "006"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "user_api_keys",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("username", sa.String(64), nullable=False),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("ciphertext", sa.Text, nullable=False),
        sa.Column("last4", sa.String(4), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("username", "provider", name="uq_user_api_keys_user_provider"),
    )
    op.create_index("ix_user_api_keys_username", "user_api_keys", ["username"])


def downgrade() -> None:
    op.drop_index("ix_user_api_keys_username", table_name="user_api_keys")
    op.drop_table("user_api_keys")
