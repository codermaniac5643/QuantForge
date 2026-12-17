"""Single sign-on identities for web users

Revision ID: 012
Revises: 011
Create Date: 2026-12-16 00:00:00

Ties a web user to an account at the central OAuth/OIDC server (issuer + subject).
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "012"
down_revision: Union[str, None] = "011"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "web_identities",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("web_users.id"), nullable=False),
        sa.Column("issuer", sa.String(300), nullable=False),
        sa.Column("subject", sa.String(200), nullable=False),
        sa.Column("email", sa.String(254), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("issuer", "subject", name="uq_web_identity_issuer_subject"),
    )
    op.create_index("ix_web_identities_user_id", "web_identities", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_web_identities_user_id", table_name="web_identities")
    op.drop_table("web_identities")
