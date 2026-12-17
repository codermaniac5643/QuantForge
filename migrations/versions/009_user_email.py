"""An optional email address on each web user

Revision ID: 009
Revises: 008
Create Date: 2026-12-13 00:00:00
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "009"
down_revision: Union[str, None] = "008"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("web_users", sa.Column("email", sa.String(254), nullable=True))
    op.execute("CREATE UNIQUE INDEX uq_web_users_email ON web_users (lower(email)) WHERE email IS NOT NULL")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uq_web_users_email")
    op.drop_column("web_users", "email")
