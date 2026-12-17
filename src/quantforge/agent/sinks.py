# src/quantforge/agent/sinks.py
"""The Postgres implementation of the audit sink. Each operation is its own transaction."""

from __future__ import annotations

import uuid
from datetime import datetime

from quantforge.agent.audit import Approval, AuditEntry, AuditError
from quantforge.database.connection import get_session
from quantforge.database.models.agent import AgentApprovalRecord, AgentAuditRecord
from quantforge.database.repositories.agent import AgentApprovalRepository, AgentAuditRepository, Scope


def _entry(r: AgentAuditRecord) -> AuditEntry:
    return AuditEntry(r.call_id, r.event, r.created_at, r.actor, r.role, r.tool, r.account, r.arguments,
                      r.decision, r.reason, r.rule, r.policy_hash, r.outcome, r.result, r.approval_id, r.id)


def _approval(r: AgentApprovalRecord) -> Approval:
    return Approval(r.id, r.call_id, r.requested_at, r.expires_at, r.status, r.requested_by,
                    r.requested_role, r.tool, r.account, r.arguments, r.reason,
                    r.decided_by, r.decided_at, r.note)


class PostgresSink:
    """With `scope`, a web user's sink: every row it writes is theirs, and it reads only theirs."""

    def __init__(self, scope: Scope | None = None) -> None:
        self.scope = scope

    @property
    def _owner(self) -> str | None:
        return self.scope.name if self.scope else None

    def record(self, entry: AuditEntry) -> None:
        with get_session() as session:
            AgentAuditRepository(session).add(AgentAuditRecord(
                id=entry.id, call_id=entry.call_id, event=entry.event, created_at=entry.at,
                actor=entry.actor, role=entry.role, tool=entry.tool, account=entry.account,
                arguments=entry.arguments, decision=entry.decision, reason=entry.reason, rule=entry.rule,
                policy_hash=entry.policy_hash, outcome=entry.outcome, result=entry.result,
                approval_id=entry.approval_id, owner=self._owner))

    def counts(self, start: datetime, end: datetime, role: str, tool: str) -> tuple[int, int]:
        with get_session() as session:
            return AgentAuditRepository(session).count_calls(start, end, role, tool, self.scope)

    def add_approval(self, approval: Approval) -> None:
        with get_session() as session:
            AgentApprovalRepository(session).add(AgentApprovalRecord(
                id=approval.id, call_id=approval.call_id, requested_at=approval.requested_at,
                expires_at=approval.expires_at, status=approval.status, requested_by=approval.requested_by,
                requested_role=approval.requested_role, tool=approval.tool, account=approval.account,
                arguments=approval.arguments, reason=approval.reason, owner=self._owner))

    def get_approval(self, approval_id: uuid.UUID) -> Approval | None:
        with get_session() as session:
            found = AgentApprovalRepository(session).get(approval_id)
            if found is not None and self.scope is not None and not self.scope.holds(found.owner):
                return None                 # another person's request
            return _approval(found) if found else None

    def decide_approval(self, approval_id, status, by, at, note) -> Approval:
        try:
            with get_session() as session:
                return _approval(AgentApprovalRepository(session).decide(approval_id, status, by, at, note))
        except ValueError as error:
            raise AuditError(str(error)) from error

    def pending(self) -> list[Approval]:
        with get_session() as session:
            return [_approval(r) for r in AgentApprovalRepository(session).pending(self.scope)]

    def entries(self, limit: int, tool: str | None = None) -> list[AuditEntry]:
        with get_session() as session:
            return [_entry(r) for r in AgentAuditRepository(session).recent(limit, tool, self.scope)]
