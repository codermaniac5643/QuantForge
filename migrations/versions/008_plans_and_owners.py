"""Plans, usage counts, and who owns each paper and agent record

Revision ID: 008
Revises: 007
Create Date: 2026-12-13 00:00:00

Existing papers and approvals go to the oldest web user (the owner account). Existing audit rows
stay NULL: the audit log is append-only, and NULL means the owner account everywhere.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision: str = "008"
down_revision: Union[str, None] = "007"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "user_plans",
        sa.Column("username", sa.String(64), primary_key=True),
        sa.Column("plan", sa.String(32), nullable=False),
        sa.Column("period", sa.String(10), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("set_by", sa.String(64), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "usage_events",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("username", sa.String(64), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ref", sa.String(100), nullable=True),
    )
    op.create_index("ix_usage_events_username", "usage_events", ["username"])

    op.add_column("papers", sa.Column("owner", sa.String(64), nullable=True))
    op.create_index("ix_papers_owner", "papers", ["owner"])
    op.add_column("agent_audit_log", sa.Column("owner", sa.String(64), nullable=True))
    op.create_index("ix_agent_audit_log_owner", "agent_audit_log", ["owner"])
    op.add_column("agent_approvals", sa.Column("owner", sa.String(64), nullable=True))
    op.create_index("ix_agent_approvals_owner", "agent_approvals", ["owner"])

    first = "(SELECT username FROM web_users ORDER BY created_at ASC LIMIT 1)"
    op.execute(f"UPDATE papers SET owner = {first} WHERE owner IS NULL")
    op.execute(f"UPDATE agent_approvals SET owner = {first} WHERE owner IS NULL")

    # Two people may each hold the same paper: the same DOI or arXiv id is unique per owner.
    op.drop_constraint("uq_papers_doi", "papers", type_="unique")
    op.drop_constraint("uq_papers_arxiv_id", "papers", type_="unique")
    op.execute("CREATE UNIQUE INDEX uq_papers_owner_doi ON papers ((coalesce(owner, '')), doi)")
    op.execute("CREATE UNIQUE INDEX uq_papers_owner_arxiv_id ON papers ((coalesce(owner, '')), arxiv_id)")


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uq_papers_owner_arxiv_id")
    op.execute("DROP INDEX IF EXISTS uq_papers_owner_doi")
    op.create_unique_constraint("uq_papers_arxiv_id", "papers", ["arxiv_id"])
    op.create_unique_constraint("uq_papers_doi", "papers", ["doi"])
    op.drop_index("ix_agent_approvals_owner", table_name="agent_approvals")
    op.drop_column("agent_approvals", "owner")
    op.drop_index("ix_agent_audit_log_owner", table_name="agent_audit_log")
    op.drop_column("agent_audit_log", "owner")
    op.drop_index("ix_papers_owner", table_name="papers")
    op.drop_column("papers", "owner")
    op.drop_index("ix_usage_events_username", table_name="usage_events")
    op.drop_table("usage_events")
    op.drop_table("user_plans")
