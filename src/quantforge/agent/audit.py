# src/quantforge/agent/audit.py
"""
The audit trail and the approval queue, behind one interface.

An audit row is never changed or deleted. Each tool call adds one `call` row
holding the decision; deciding an approval adds an `approval` row. The approval
itself is the only record that changes, and only once: PENDING to a final state.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta
from typing import Protocol
from zoneinfo import ZoneInfo

APPROVAL_STATES = ("PENDING", "APPROVED", "REJECTED", "EXPIRED")


class AuditError(Exception):
    """The audit trail or approval queue refused an operation."""


@dataclass(frozen=True)
class AuditEntry:
    call_id: uuid.UUID
    event: str                      # "call" or "approval"
    at: datetime
    actor: str
    role: str
    tool: str
    account: str | None
    arguments: dict
    decision: str                   # allow | deny | require_approval
    reason: str
    rule: str | None
    policy_hash: str
    outcome: str                    # executed | failed | denied | pending | approved_executed | approved_failed | rejected | expired
    result: dict | None = None
    approval_id: uuid.UUID | None = None
    id: uuid.UUID = field(default_factory=uuid.uuid4)


@dataclass(frozen=True)
class Approval:
    id: uuid.UUID
    call_id: uuid.UUID
    requested_at: datetime
    expires_at: datetime
    status: str
    requested_by: str
    requested_role: str
    tool: str
    account: str | None
    arguments: dict
    reason: str
    decided_by: str | None = None
    decided_at: datetime | None = None
    note: str | None = None


class AuditSink(Protocol):
    def record(self, entry: AuditEntry) -> None: ...
    def counts(self, start: datetime, end: datetime, role: str, tool: str) -> tuple[int, int]:
        """(calls by this role, calls of this tool that passed the policy) in [start, end)."""
    def add_approval(self, approval: Approval) -> None: ...
    def get_approval(self, approval_id: uuid.UUID) -> Approval | None: ...
    def decide_approval(self, approval_id: uuid.UUID, status: str, by: str,
                        at: datetime, note: str | None) -> Approval: ...
    def pending(self) -> list[Approval]: ...
    def entries(self, limit: int, tool: str | None = None) -> list[AuditEntry]: ...


def day_bounds(day: date, zone: str) -> tuple[datetime, datetime]:
    tz = ZoneInfo(zone)
    start = datetime.combine(day, time.min, tzinfo=tz)
    return start, start + timedelta(days=1)


class MemorySink:
    """For tests and dry runs; keeps everything in lists."""

    def __init__(self) -> None:
        self.rows: list[AuditEntry] = []
        self.approvals: dict[uuid.UUID, Approval] = {}

    def record(self, entry: AuditEntry) -> None:
        self.rows.append(entry)

    def counts(self, start: datetime, end: datetime, role: str, tool: str) -> tuple[int, int]:
        today = [r for r in self.rows if r.event == "call" and start <= r.at < end]
        return (sum(r.role == role for r in today),
                sum(r.tool == tool and r.decision != "deny" for r in today))

    def add_approval(self, approval: Approval) -> None:
        self.approvals[approval.id] = approval

    def get_approval(self, approval_id: uuid.UUID) -> Approval | None:
        return self.approvals.get(approval_id)

    def decide_approval(self, approval_id, status, by, at, note) -> Approval:
        current = self.approvals.get(approval_id)
        if current is None:
            raise AuditError(f"no approval {approval_id}")
        if current.status != "PENDING":
            raise AuditError(f"approval {approval_id} is already {current.status}")
        self.approvals[approval_id] = replace(current, status=status, decided_by=by, decided_at=at, note=note)
        return self.approvals[approval_id]

    def pending(self) -> list[Approval]:
        return sorted((a for a in self.approvals.values() if a.status == "PENDING"),
                      key=lambda a: a.requested_at)

    def entries(self, limit: int, tool: str | None = None) -> list[AuditEntry]:
        rows = [r for r in self.rows if tool is None or r.tool == tool]
        return sorted(rows, key=lambda r: r.at, reverse=True)[:limit]
