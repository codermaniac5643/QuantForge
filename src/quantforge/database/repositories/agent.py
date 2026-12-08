# src/quantforge/database/repositories/agent.py
"""Repository for the agent's audit trail and approvals. The caller manages the session."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from quantforge.database.models.agent import AgentApprovalRecord, AgentAuditRecord

APPROVAL_STATUSES = ("PENDING", "APPROVED", "REJECTED", "EXPIRED")


class AgentAuditRepository:
    """Adds audit rows and counts them. There is deliberately no update or delete."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def add(self, record: AgentAuditRecord) -> AgentAuditRecord:
        self.session.add(record)
        self.session.flush()
        return record

    def count_calls(self, start: datetime, end: datetime, role: str, tool: str) -> tuple[int, int]:
        """(calls by the role, calls of the tool that were not denied) in [start, end)."""
        base = select(func.count()).select_from(AgentAuditRecord).where(
            AgentAuditRecord.event == "call",
            AgentAuditRecord.created_at >= start, AgentAuditRecord.created_at < end)
        by_role = self.session.scalar(base.where(AgentAuditRecord.role == role)) or 0
        of_tool = self.session.scalar(base.where(
            AgentAuditRecord.tool == tool, AgentAuditRecord.decision != "deny")) or 0
        return int(by_role), int(of_tool)

    def recent(self, limit: int, tool: str | None = None) -> list[AgentAuditRecord]:
        query = select(AgentAuditRecord).order_by(AgentAuditRecord.created_at.desc()).limit(limit)
        if tool:
            query = query.where(AgentAuditRecord.tool == tool)
        return list(self.session.scalars(query))

    def for_call(self, call_id: UUID) -> list[AgentAuditRecord]:
        query = (select(AgentAuditRecord).where(AgentAuditRecord.call_id == call_id)
                 .order_by(AgentAuditRecord.created_at))
        return list(self.session.scalars(query))


class AgentApprovalRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def add(self, record: AgentApprovalRecord) -> AgentApprovalRecord:
        record.status = record.status or "PENDING"
        self._known(record.status)
        self.session.add(record)
        self.session.flush()
        return record

    def get(self, approval_id: UUID) -> AgentApprovalRecord | None:
        return self.session.get(AgentApprovalRecord, approval_id)

    def decide(self, approval_id: UUID, status: str, by: str, at: datetime,
               note: str | None) -> AgentApprovalRecord:
        """Close a pending approval. A decided approval never changes."""
        self._known(status)
        if status == "PENDING":
            raise ValueError("an approval is decided with APPROVED, REJECTED or EXPIRED")
        record = self.get(approval_id)
        if record is None:
            raise ValueError(f"approval {approval_id} not found")
        if record.status != "PENDING":
            raise ValueError(f"approval {approval_id} is already {record.status}")
        record.status, record.decided_by, record.decided_at, record.note = status, by, at, note
        self.session.flush()
        return record

    def pending(self) -> list[AgentApprovalRecord]:
        query = (select(AgentApprovalRecord).where(AgentApprovalRecord.status == "PENDING")
                 .order_by(AgentApprovalRecord.requested_at))
        return list(self.session.scalars(query))

    @staticmethod
    def _known(status: str) -> None:
        if status not in APPROVAL_STATUSES:
            raise ValueError(f"unknown approval status {status!r}")
