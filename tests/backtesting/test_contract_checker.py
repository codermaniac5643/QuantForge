"""Contract schema and checker tests (Milestone 19)."""

import copy
import uuid

import pytest
from pydantic import ValidationError

from quantforge.backtesting.checker import ContractState, check_contract, spec_hash
from quantforge.backtesting.contract import StrategyContract

SID, PID = str(uuid.uuid4()), str(uuid.uuid4())


def rule(rid, text):
    return {"rule_id": rid, "description": text}


def make_spec():
    return {
        "strategy_id": SID, "paper_id": PID, "version": 2, "variant": "base",
        "modifications": [{"rules": [rule("mod_1", "Use a 6-month average.")]}],
        "pillars": {
            "asset_selection": {"rules": [rule("universe_1", "Five asset classes, total return.")]},
            "entry_signal": {"rules": [rule("entry_1", "Buy when price is above the 10-month average.")]},
            "exit": {"rules": [rule("exit_1", "Sell when price is below the 10-month average at month end.")]},
            "position_sizing": {"rules": [rule("size_1", "Each asset receives 20% of funds.")]},
            "backtesting": {"rules": [rule("bt_1", "No costs.")]},
        },
    }


def make_contract(spec=None):
    return {
        "contract_schema": 1, "contract_id": "demo", "contract_version": 1, "title": "Demo",
        "strategy_id": SID, "paper_id": PID, "spec_version": 2,
        "spec_sha256": spec_hash(spec or make_spec()), "bar": "1mo",
        "universe": {"assets": ["a", "b"], "sources": ["spec:universe_1"]},
        "data": {"fields": ["close"], "adjustment": "total_return", "sources": ["spec:universe_1"]},
        "indicators": {"sma10": {"kind": "sma", "inputs": ["close"], "params": {"period": 10},
                                 "sources": ["spec:entry_1"]}},
        "long": {"entry": {"when": {"op": "gt", "args": ["close", "sma10"]}, "sources": ["spec:entry_1"]},
                 "exit": {"when": {"op": "lt", "args": ["close", "sma10"]}, "sources": ["spec:exit_1"]}},
        "fill": {"mode": "signal_close", "sources": ["spec:exit_1"]},
        "schedule": {"evaluate": "month_end", "rebalance": "month_end", "sources": ["spec:exit_1"]},
        "sizing": {"kind": "fixed_weight", "params": {"weight": {"percent": 20}}, "sources": ["spec:size_1"]},
        "cash": {"sources": ["spec:bt_1"]},
        "costs": {"model": "none", "sources": ["spec:bt_1"]},
        "ties": [{"case": "entry_exit_equality", "rule": "keep_current_state", "sources": ["decision:d1"]}],
        "decisions": [{"id": "d1", "text": "Keep the current state on a tie.", "status": "accepted",
                       "decided_by": "user", "recorded_in": "review.md"}],
    }


@pytest.fixture
def root(tmp_path):
    (tmp_path / "review.md").write_text("review")
    return tmp_path


def check(data, root, spec=None, status="approved"):
    return check_contract(StrategyContract.model_validate(data), spec or make_spec(), status, root)


def test_good_contract_has_no_errors_and_knows_its_warmup(root):
    report = check(make_contract(), root)
    assert report.errors == [] and report.clarifications == []
    assert report.warmup_bars == 10
    assert report.state is ContractState.READY


@pytest.mark.parametrize("status", ["superseded", "rejected", "under_review"])
def test_only_an_approved_spec_passes(root, status):
    assert check(make_contract(), root, status=status).state is ContractState.INVALID


def test_changed_spec_rules_fail_the_hash(root):
    changed = make_spec()
    changed["pillars"]["entry_signal"]["rules"][0]["description"] = "Buy above the 12-month average."
    assert any("differ" in e for e in check(make_contract(), root, spec=changed).errors)


@pytest.mark.parametrize("where,value", [("period", 12), ("period", 1), ("weight", {"percent": 25}),
                                         ("weight", 20)])
def test_number_must_come_from_a_cited_rule(root, where, value):
    data = make_contract()
    target = data["indicators"]["sma10"] if where == "period" else data["sizing"]
    target["params"][where] = value
    assert any("not stated" in e for e in check(data, root).errors)


def test_dropped_trading_rule_is_an_error_unless_excused(root):
    spec = make_spec()
    spec["pillars"]["exit"]["rules"].append(rule("exit_2", "Also sell after a crash."))
    data = make_contract(spec)
    assert any("exit_2" in e for e in check(data, root, spec=spec).errors)
    data["not_used"] = [{"rule_id": "exit_2", "reason": "Belongs to a different test."}]
    assert check(data, root, spec=spec).errors == []


@pytest.mark.parametrize("source", ["spec:nope", "spec:mod_1", "decision:nope", "quantforge_added"])
def test_bad_sources_are_errors(root, source):
    data = make_contract()
    data["fill"]["sources"] = [source]
    assert check(data, root).errors


def test_proposed_decision_and_missing_tie_need_a_person(root):
    data = make_contract()
    data["decisions"][0].update(status="proposed", decided_by=None)
    assert check(data, root).state is ContractState.REQUIRES_CLARIFICATION
    data = make_contract()
    data["ties"] = []
    assert check(data, root).state is ContractState.REQUIRES_CLARIFICATION


def test_missing_decision_file_is_an_error(tmp_path):
    assert any("does not exist" in e for e in check(make_contract(), tmp_path).errors)


def test_unknown_capability_is_reported_not_substituted(root):
    data = make_contract()
    data["indicators"]["sma10"]["kind"] = "hull_average"
    report = check(data, root)
    assert report.errors == [] and "indicator hull_average" in report.missing_capabilities


def test_wiring_errors(root):
    data = make_contract()
    data["long"]["entry"]["when"]["args"] = ["close", "ghost"]
    assert any("unknown series 'ghost'" in e for e in check(data, root).errors)
    data = make_contract()
    data["indicators"]["sma10"]["inputs"] = ["sma10"]
    assert any("loop" in e for e in check(data, root).errors)
    data = make_contract()
    data["long"]["exit"] = None
    assert any("no exit rule and no stop" in e for e in check(data, root).errors)


def test_lag_extends_warmup(root):
    data = make_contract()
    data["long"]["entry"]["when"]["args"] = ["close", {"ref": "sma10", "lag": 1}]
    assert check(data, root).warmup_bars == 11


@pytest.mark.parametrize("change", [
    lambda d: d["long"]["entry"]["when"]["args"].__setitem__(1, {"ref": "sma10", "lag": -1}),
    lambda d: d["long"]["entry"]["when"]["args"].__setitem__(1, 100.0),
    lambda d: d["long"]["entry"]["when"].__setitem__("args", ["close"]),
    lambda d: d.__setitem__("long", None),
    lambda d: d.__setitem__("surprise", 1),
])
def test_schema_refuses(change):
    data = copy.deepcopy(make_contract())
    change(data)
    with pytest.raises(ValidationError):
        StrategyContract.model_validate(data)


def test_a_tie_answer_must_fit_its_case():
    data = make_contract()
    data["ties"][0]["rule"] = "stay_in_position"
    with pytest.raises(ValidationError):
        StrategyContract.model_validate(data)


@pytest.mark.parametrize("change", [{"decided_by": None}, {"status": "proposed"}])
def test_accepted_decisions_name_who_decided(change):
    data = make_contract()
    data["decisions"][0].update(change)
    with pytest.raises(ValidationError):
        StrategyContract.model_validate(data)
