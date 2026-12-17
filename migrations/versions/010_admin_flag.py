"""An admin flag on web users

Revision ID: 010
Revises: 009
Create Date: 2026-12-13 00:00:00

The user created first (the owner account) becomes the first admin.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "010"
down_revision: Union[str, None] = "009"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("web_users", sa.Column("is_admin", sa.Boolean, nullable=False, server_default=sa.false()))
    op.execute("UPDATE web_users SET is_admin = true WHERE id = (SELECT id FROM web_users ORDER BY created_at ASC LIMIT 1)")


def downgrade() -> None:
    op.drop_column("web_users", "is_admin")
