# migrations/versions/004_agent_audit.py
"""Add the agent's audit log and approvals

Revision ID: 004
Revises: 003
Create Date: 2026-12-08 00:00:00

The audit log is append-only: a trigger refuses UPDATE and DELETE.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID
from alembic import op

revision: str = "004"
down_revision: Union[str, None] = "003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "agent_audit_log",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("call_id", UUID(as_uuid=True), nullable=False),
        sa.Column("event", sa.String(20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("actor", sa.String(100), nullable=False),
        sa.Column("role", sa.String(20), nullable=False),
        sa.Column("tool", sa.String(100), nullable=False),
        sa.Column("account", sa.String(100), nullable=True),
        sa.Column("arguments", sa.JSON, nullable=False),
        sa.Column("decision", sa.String(20), nullable=False),
        sa.Column("reason", sa.Text, nullable=False),
        sa.Column("rule", sa.String(200), nullable=True),
        sa.Column("policy_hash", sa.String(64), nullable=False),
        sa.Column("outcome", sa.String(30), nullable=False),
        sa.Column("result", sa.JSON, nullable=True),
        sa.Column("approval_id", UUID(as_uuid=True), nullable=True),
    )
    for column in ("call_id", "created_at", "role", "tool", "account", "approval_id"):
        op.create_index(f"ix_agent_audit_log_{column}", "agent_audit_log", [column])
    op.execute("""
        CREATE FUNCTION agent_audit_log_no_change() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'agent_audit_log is append-only';
        END;
        $$ LANGUAGE plpgsql;
    """)
    op.execute("""
        CREATE TRIGGER agent_audit_log_append_only
        BEFORE UPDATE OR DELETE ON agent_audit_log
        FOR EACH ROW EXECUTE FUNCTION agent_audit_log_no_change();
    """)

    op.create_table(
        "agent_approvals",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("call_id", UUID(as_uuid=True), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="PENDING"),
        sa.Column("requested_by", sa.String(100), nullable=False),
        sa.Column("requested_role", sa.String(20), nullable=False),
        sa.Column("tool", sa.String(100), nullable=False),
        sa.Column("account", sa.String(100), nullable=True),
        sa.Column("arguments", sa.JSON, nullable=False),
        sa.Column("reason", sa.Text, nullable=False),
        sa.Column("decided_by", sa.String(100), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("note", sa.Text, nullable=True),
    )
    op.create_index("ix_agent_approvals_call_id", "agent_approvals", ["call_id"])
    op.create_index("ix_agent_approvals_status", "agent_approvals", ["status"])


def downgrade() -> None:
    op.drop_table("agent_approvals")
    op.execute("DROP TRIGGER IF EXISTS agent_audit_log_append_only ON agent_audit_log")
    op.execute("DROP FUNCTION IF EXISTS agent_audit_log_no_change()")
    op.drop_table("agent_audit_log")
