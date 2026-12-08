import uuid
from datetime import datetime, timedelta, timezone

import pytest

from quantforge.database.models.agent import AgentApprovalRecord, AgentAuditRecord
from quantforge.database.repositories.agent import AgentApprovalRepository, AgentAuditRepository

NOW = datetime(2026, 12, 8, 4, 0, tzinfo=timezone.utc)


def audit(**changes):
    values = dict(call_id=uuid.uuid4(), event="call", created_at=NOW, actor="agent", role="agent",
                  tool="freeze_account", account="paper_mix", arguments={"reason": "x"}, decision="allow",
                  reason="allowed", rule="tools.freeze_account.effect", policy_hash="h" * 64, outcome="executed")
    values.update(changes)
    return AgentAuditRecord(**values)


def approval(**changes):
    values = dict(call_id=uuid.uuid4(), requested_at=NOW, expires_at=NOW + timedelta(hours=24),
                  requested_by="agent", requested_role="agent", tool="unfreeze_account", account="paper_mix",
                  arguments={}, reason="r")
    values.update(changes)
    return AgentApprovalRecord(**values)


def test_audit_rows_are_counted_by_role_and_by_tool(session):
    repo = AgentAuditRepository(session)
    repo.add(audit())
    repo.add(audit(decision="deny", outcome="denied"))
    repo.add(audit(tool="list_accounts", account=None))
    repo.add(audit(event="approval", outcome="approved_executed"))      # not a call: not counted
    start, end = NOW - timedelta(hours=1), NOW + timedelta(hours=1)
    assert repo.count_calls(start, end, "agent", "freeze_account") == (3, 1)
    assert repo.count_calls(end, end + timedelta(days=1), "agent", "freeze_account") == (0, 0)


def test_recent_rows_and_the_rows_of_one_call(session):
    repo = AgentAuditRepository(session)
    call_id = uuid.uuid4()
    repo.add(audit(call_id=call_id, outcome="pending", decision="require_approval"))
    repo.add(audit(call_id=call_id, event="approval", created_at=NOW + timedelta(minutes=5),
                   outcome="approved_executed"))
    repo.add(audit(tool="read_spend", account=None, created_at=NOW - timedelta(days=1)))
    assert [r.event for r in repo.for_call(call_id)] == ["call", "approval"]
    assert [r.tool for r in repo.recent(10, "read_spend")] == ["read_spend"]
    assert repo.recent(2)[0].created_at >= repo.recent(2)[1].created_at


def test_an_approval_is_decided_once(session):
    repo = AgentApprovalRepository(session)
    saved = repo.add(approval())
    assert [a.id for a in repo.pending()] == [saved.id]
    decided = repo.decide(saved.id, "APPROVED", "Kushal", NOW, "ok")
    assert decided.status == "APPROVED" and decided.decided_by == "Kushal" and repo.pending() == []
    with pytest.raises(ValueError, match="already APPROVED"):
        repo.decide(saved.id, "REJECTED", "Kushal", NOW, None)
    with pytest.raises(ValueError):
        repo.decide(uuid.uuid4(), "APPROVED", "x", NOW, None)
    with pytest.raises(ValueError, match="unknown"):
        repo.add(approval(status="MAYBE"))
    with pytest.raises(ValueError, match="APPROVED, REJECTED or EXPIRED"):
        repo.decide(repo.add(approval()).id, "PENDING", "x", NOW, None)
