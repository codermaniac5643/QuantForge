import json
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from quantforge.agent.audit import AuditError, MemorySink
from quantforge.agent.policy import Policy, PolicyEngine, ToolCall, Usage, load_policy
from quantforge.agent.runtime import AgentRuntime
from quantforge.agent.tools import ToolContext, build_tools

REPO = Path(__file__).resolve().parents[2]
START = datetime(2026, 12, 8, 4, 0, tzinfo=timezone.utc)


def policy_dict(**changes):
    raw = json.loads((REPO / "config" / "agent_policy.json").read_text(encoding="utf-8"))
    raw.update(changes)
    return raw


def engine(**changes):
    return PolicyEngine(Policy.model_validate(policy_dict(**changes)), "hash")


def call(tool, role="agent", account="paper_mix", **arguments):
    if account is not None:
        arguments["account"] = account
    return ToolCall(tool, role, role, account, arguments)


def test_the_real_policy_file_is_valid():
    policy, digest = load_policy(REPO / "config" / "agent_policy.json")
    assert len(digest) == 64 and "place_order" in policy.never and policy.tools["freeze_account"].roles


def test_unlisted_and_never_tools_are_denied_whatever_the_role():
    e = engine()
    assert e.evaluate(call("mystery"), Usage()).outcome == "deny"
    for role in ("agent", "owner"):
        decision = e.evaluate(call("place_order", role), Usage())
        assert decision.outcome == "deny" and decision.rule == "never.place_order"


def test_a_tool_cannot_be_both_never_and_allowed():
    raw = policy_dict()
    raw["never"]["freeze_account"] = "no"
    with pytest.raises(ValueError, match="both"):
        Policy.model_validate(raw)


def test_effect_can_differ_by_role():
    e = engine()
    assert e.evaluate(call("unfreeze_account", "agent", reason="ok"), Usage()).outcome == "require_approval"
    assert e.evaluate(call("unfreeze_account", "owner", reason="ok"), Usage()).outcome == "allow"


def test_account_scope_and_argument_limits():
    e = engine()
    assert e.evaluate(call("freeze_account", account="other", reason="x"), Usage()).rule.endswith("accounts")
    low = e.evaluate(call("set_alert_threshold", name="stale_days", value=0), Usage())
    assert low.outcome == "deny" and "below the minimum" in low.reason
    bad = e.evaluate(call("set_alert_threshold", name="made_up", value=5), Usage())
    assert bad.outcome == "deny" and "must be one of" in bad.reason
    assert e.evaluate(call("set_alert_threshold", name="stale_days", value=5), Usage()).outcome == "allow"


def test_daily_limits_and_the_off_switch():
    e = engine()
    assert e.evaluate(call("freeze_account", reason="x"), Usage(calls_of_tool=5)).rule.endswith("max_per_day")
    assert e.evaluate(call("freeze_account", reason="x"), Usage(calls_by_role=300)).rule == "limits"
    assert engine(enabled=False).evaluate(call("list_accounts", account=None), Usage()).rule == "enabled"


def test_risk_caps_are_refused_with_their_reason():
    decision = engine().evaluate(call("raise_risk_cap", value=5), Usage())
    assert decision.outcome == "deny" and "overlay" in decision.reason


# --- runtime ---------------------------------------------------------------------------------

@pytest.fixture()
def world(tmp_path):
    accounts = tmp_path / "accounts"
    for name in ("paper_mix", "paper_lowvol"):
        (accounts / name).mkdir(parents=True)
        (accounts / name / "account.json").write_text(json.dumps({
            "account_id": name, "kind": "ranking", "definition": "d", "experiment": "e",
            "cost_profile": "c", "start": "2026-12-04", "starting_capital": 100.0,
            "rules_hash": "h", "opened_at": "t"}))
    clock = {"now": START}
    sink = MemorySink()
    policy = Policy.model_validate(policy_dict())
    context = ToolContext(accounts_dir=accounts, config_dir=REPO / "config",
                          alert_defaults=policy.alert_defaults, actor="")
    runtime = AgentRuntime(PolicyEngine(policy, "hash"), build_tools(), sink, context, lambda: clock["now"])
    return runtime, sink, accounts, clock


def test_an_allowed_call_runs_and_leaves_one_audit_row(world):
    runtime, sink, accounts, _ = world
    result = runtime.call("agent", "agent", "freeze_account", {"account": "paper_mix", "reason": "stale data"})
    assert result.outcome == "executed" and result.result["frozen"] is True
    settings = json.loads((accounts / "paper_mix" / "settings.json").read_text())
    assert settings["frozen"] is True and settings["version"] == 1
    assert len((accounts / "paper_mix" / "settings_history.jsonl").read_text().splitlines()) == 1
    assert [(r.outcome, r.decision, r.policy_hash) for r in sink.rows] == [("executed", "allow", "hash")]


def test_a_denied_call_does_not_run_and_is_still_recorded(world):
    runtime, sink, accounts, _ = world
    result = runtime.call("agent", "agent", "place_order", {"account": "paper_mix"})
    assert result.outcome == "denied" and not (accounts / "paper_mix" / "settings.json").exists()
    assert sink.rows[-1].outcome == "denied" and sink.rows[-1].rule == "never.place_order"


def test_invalid_arguments_are_refused_before_anything_runs(world):
    runtime, sink, _, _ = world
    result = runtime.call("agent", "agent", "freeze_account", {"account": "paper_mix"})   # no reason
    assert result.outcome == "denied" and "invalid arguments" in result.reason
    extra = runtime.call("agent", "agent", "freeze_account", {"account": "paper_mix", "reason": "x", "oops": 1})
    assert extra.outcome == "denied"


def test_the_agent_cannot_unfreeze_without_the_owner(world):
    runtime, sink, accounts, _ = world
    runtime.call("owner", "owner", "freeze_account", {"account": "paper_mix", "reason": "check"})
    asked = runtime.call("agent", "agent", "unfreeze_account", {"account": "paper_mix", "reason": "looks fine"})
    assert asked.outcome == "pending" and asked.approval_id
    assert json.loads((accounts / "paper_mix" / "settings.json").read_text())["frozen"] is True
    done = runtime.approve(asked.approval_id, by="Kushal", note="checked")
    assert done.outcome == "approved_executed"
    assert json.loads((accounts / "paper_mix" / "settings.json").read_text())["frozen"] is False
    assert [r.outcome for r in sink.rows][-2:] == ["pending", "approved_executed"]
    with pytest.raises(AuditError, match="already APPROVED"):
        runtime.approve(asked.approval_id, by="Kushal")


def test_approval_rules_role_self_approval_expiry_and_policy_change(world):
    runtime, sink, accounts, clock = world
    runtime.call("owner", "owner", "freeze_account", {"account": "paper_mix", "reason": "check"})

    def ask():
        return runtime.call("agent", "agent", "unfreeze_account", {"account": "paper_mix", "reason": "r"}).approval_id

    first = ask()
    with pytest.raises(AuditError, match="only the owner"):
        runtime.approve(first, by="agent", role="agent")
    with pytest.raises(AuditError, match="not decided by the one who asked"):
        runtime.approve(first, by="agent")
    assert sink.get_approval(first).status == "PENDING" and sink.rows[-1].outcome == "denied"

    clock["now"] = START + timedelta(hours=25)
    with pytest.raises(AuditError, match="expired"):
        runtime.approve(first, by="Kushal")
    assert sink.get_approval(first).status == "EXPIRED"

    second = ask()
    runtime.engine.policy.tools["unfreeze_account"] = runtime.engine.policy.tools["unfreeze_account"].model_copy(
        update={"effect": "deny"})
    with pytest.raises(AuditError, match="policy no longer allows"):
        runtime.approve(second, by="Kushal")
    assert sink.get_approval(second).status == "REJECTED"
    assert json.loads((accounts / "paper_mix" / "settings.json").read_text())["frozen"] is True


def test_rejecting_leaves_the_account_alone(world):
    runtime, sink, accounts, _ = world
    runtime.call("owner", "owner", "freeze_account", {"account": "paper_mix", "reason": "check"})
    asked = runtime.call("agent", "agent", "unfreeze_account", {"account": "paper_mix", "reason": "r"})
    runtime.reject(asked.approval_id, by="Kushal", note="not yet")
    assert sink.get_approval(asked.approval_id).status == "REJECTED"
    assert json.loads((accounts / "paper_mix" / "settings.json").read_text())["frozen"] is True


def test_call_limits_count_denied_attempts_by_role_and_only_passed_calls_by_tool(world):
    runtime, sink, _, _ = world
    for i in range(5):
        assert runtime.call("agent", "agent", "set_alert_threshold",
                            {"account": "paper_mix", "name": "stale_days", "value": 4 + i % 2}).outcome == "executed"
    runtime.call("agent", "agent", "set_alert_threshold", {"account": "paper_mix", "name": "stale_days", "value": 0})
    ok = [runtime.call("agent", "agent", "set_alert_threshold",
                       {"account": "paper_mix", "name": "stale_days", "value": 6}) for _ in range(6)]
    # 5 passed earlier, the refused one does not count against the tool, so 5 more pass and the 11th is refused
    assert [r.outcome for r in ok] == ["executed"] * 5 + ["denied"] and "10 times" in ok[-1].reason


def test_proposals_apply_nothing_and_listing_works(world):
    runtime, _, accounts, _ = world
    proposal = runtime.call("agent", "agent", "propose_change",
                            {"account": "paper_mix", "summary": "cut the momentum half to 40%"})
    assert proposal.result["applied"] is False
    assert (accounts / "paper_mix" / "proposals.jsonl").read_text().count("\n") == 1
    listed = runtime.call("agent", "agent", "list_accounts", {})
    assert {a["account"] for a in listed.result["accounts"]} == {"paper_mix", "paper_lowvol"}
