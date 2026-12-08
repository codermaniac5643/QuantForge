# src/quantforge/agent/runtime.py
"""
The runtime: the one path from a request to an action.

    request -> policy decision -> (run | wait for approval | refuse) -> audit row

Nothing runs before the policy has decided, every outcome leaves a row, and an
approval is decided only by the owner and never by whoever asked.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from pydantic import ValidationError

from quantforge.agent.audit import Approval, AuditEntry, AuditError, AuditSink, day_bounds
from quantforge.agent.policy import Decision, PolicyEngine, ToolCall, Usage
from quantforge.agent.tools import Tool, ToolContext


@dataclass(frozen=True)
class CallResult:
    call_id: uuid.UUID
    decision: str                  # allow | deny | require_approval
    outcome: str                   # executed | failed | denied | pending
    reason: str
    result: dict | None = None
    approval_id: uuid.UUID | None = None


class AgentRuntime:
    def __init__(self, engine: PolicyEngine, tools: dict[str, Tool], sink: AuditSink, context: ToolContext,
                 now: Callable[[], datetime] | None = None) -> None:
        self.engine, self.tools, self.sink, self.context = engine, tools, sink, context
        self._zone = ZoneInfo(engine.policy.timezone)
        self._now = now or (lambda: datetime.now(timezone.utc))
        self.context.now = self._now

    # --- helpers ---------------------------------------------------------------------------

    def _usage(self, role: str, tool: str) -> Usage:
        today: date = self._now().astimezone(self._zone).date()
        start, end = day_bounds(today, self.engine.policy.timezone)
        by_role, of_tool = self.sink.counts(start, end, role, tool)
        return Usage(by_role, of_tool)

    def _row(self, call_id: uuid.UUID, event: str, call: ToolCall, decision: Decision, outcome: str,
             result: dict | None = None, approval_id: uuid.UUID | None = None,
             actor: str | None = None, role: str | None = None) -> None:
        self.sink.record(AuditEntry(
            call_id=call_id, event=event, at=self._now(), actor=actor or call.actor, role=role or call.role,
            tool=call.tool, account=call.account, arguments=call.arguments, decision=decision.outcome,
            reason=decision.reason, rule=decision.rule, policy_hash=self.engine.policy_hash,
            outcome=outcome, result=result, approval_id=approval_id))

    def _run(self, tool: Tool, call: ToolCall, actor: str) -> tuple[bool, dict]:
        self.context.actor = actor
        try:
            args = tool.args_model.model_validate(call.arguments)
            return True, tool.handler(self.context, args)
        except Exception as error:      # a handler failure is an outcome, never a crash
            return False, {"error": f"{type(error).__name__}: {error}"}

    def _check_arguments(self, tool: Tool, call: ToolCall) -> Decision | None:
        try:
            tool.args_model.model_validate(call.arguments)
        except ValidationError as error:
            first = error.errors()[0]
            where = ".".join(str(p) for p in first["loc"]) or "arguments"
            return Decision("deny", f"invalid arguments: {where}: {first['msg']}", "arguments")
        return None

    # --- calling a tool --------------------------------------------------------------------

    def call(self, role: str, actor: str, tool: str, arguments: dict | None = None,
             reason: str = "") -> CallResult:
        arguments = dict(arguments or {})
        call = ToolCall(tool, role, actor, arguments.get("account"), arguments)
        call_id = uuid.uuid4()
        decision = self.engine.evaluate(call, self._usage(role, tool))
        definition = self.tools.get(tool)
        if decision.outcome != "deny":
            if definition is None:
                decision = Decision("deny", f"{tool!r} has no implementation", "registry")
            elif (problem := self._check_arguments(definition, call)) is not None:
                decision = problem
        if decision.outcome == "deny":
            self._row(call_id, "call", call, decision, "denied")
            return CallResult(call_id, "deny", "denied", decision.reason)
        if decision.outcome == "require_approval":
            now = self._now()
            approval = Approval(
                id=uuid.uuid4(), call_id=call_id, requested_at=now,
                expires_at=now + timedelta(hours=decision.expires_hours or 24), status="PENDING",
                requested_by=actor, requested_role=role, tool=tool, account=call.account,
                arguments=arguments, reason=reason or decision.reason)
            self.sink.add_approval(approval)
            self._row(call_id, "call", call, decision, "pending", approval_id=approval.id)
            return CallResult(call_id, "require_approval", "pending", decision.reason, approval_id=approval.id)
        ok, result = self._run(definition, call, actor)
        self._row(call_id, "call", call, decision, "executed" if ok else "failed", result)
        return CallResult(call_id, "allow", "executed" if ok else "failed", decision.reason, result)

    # --- the owner decides ----------------------------------------------------------------

    def _decision_row(self, approval: Approval, decision: Decision, outcome: str, by: str, role: str,
                      result: dict | None = None) -> None:
        call = ToolCall(approval.tool, approval.requested_role, approval.requested_by, approval.account,
                        approval.arguments)
        self._row(approval.call_id, "approval", call, decision, outcome, result, approval.id, actor=by, role=role)

    def _refuse(self, approval: Approval, by: str, role: str, reason: str, rule: str) -> AuditError:
        self._decision_row(approval, Decision("deny", reason, rule), "denied", by, role)
        return AuditError(reason)

    def approve(self, approval_id: uuid.UUID, by: str, note: str = "", role: str = "owner") -> CallResult:
        approval = self.sink.get_approval(approval_id)
        if approval is None:
            raise AuditError(f"no approval {approval_id}")
        if role != "owner":
            raise self._refuse(approval, by, role, "only the owner may decide an approval", "approvals.role")
        if by == approval.requested_by:
            raise self._refuse(approval, by, role, "an approval is not decided by the one who asked",
                               "approvals.self")
        if approval.status != "PENDING":
            raise AuditError(f"approval {approval_id} is already {approval.status}")
        now = self._now()
        if now > approval.expires_at:
            self.sink.decide_approval(approval_id, "EXPIRED", by, now, "expired before it was decided")
            self._decision_row(approval, Decision("deny", "the approval expired", "approvals.expiry"),
                               "expired", by, role)
            raise AuditError("the approval has expired; ask again")
        call = ToolCall(approval.tool, approval.requested_role, approval.requested_by, approval.account,
                        approval.arguments)
        again = self.engine.evaluate(call, self._usage(call.role, call.tool), approved=True)
        definition = self.tools.get(call.tool)
        if again.outcome != "allow" or definition is None:
            reason = again.reason if again.outcome != "allow" else f"{call.tool!r} has no implementation"
            self.sink.decide_approval(approval_id, "REJECTED", "policy", now, f"policy no longer allows it: {reason}")
            self._decision_row(approval, Decision("deny", reason, again.rule), "rejected", "policy", "policy")
            raise AuditError(f"the policy no longer allows this: {reason}")
        self.sink.decide_approval(approval_id, "APPROVED", by, now, note or None)
        ok, result = self._run(definition, call, f"{approval.requested_by} (approved by {by})")
        self._decision_row(approval, Decision("allow", note or "approved by the owner", "approvals"),
                           "approved_executed" if ok else "approved_failed", by, role, result)
        return CallResult(approval.call_id, "allow", "approved_executed" if ok else "approved_failed",
                          note or "approved by the owner", result, approval.id)

    def reject(self, approval_id: uuid.UUID, by: str, note: str = "", role: str = "owner") -> None:
        approval = self.sink.get_approval(approval_id)
        if approval is None:
            raise AuditError(f"no approval {approval_id}")
        if role != "owner":
            raise self._refuse(approval, by, role, "only the owner may decide an approval", "approvals.role")
        if approval.status != "PENDING":
            raise AuditError(f"approval {approval_id} is already {approval.status}")
        self.sink.decide_approval(approval_id, "REJECTED", by, self._now(), note or None)
        self._decision_row(approval, Decision("deny", note or "rejected by the owner", "approvals"),
                           "rejected", by, role)
