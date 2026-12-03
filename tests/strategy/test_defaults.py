# tests/strategy/test_defaults.py

import json
import uuid

import pytest

from quantforge.strategy.defaults import (
    default_risk_rule,
    load_default_risk_pct,
    risk_management_absent,
)
from quantforge.strategy.extraction.postprocess import relocate_risk_rules
from quantforge.strategy.models.enums import CompletenessClass, ExtractionMethod, ProvenanceLabel
from quantforge.strategy.models.spec import PillarData, RuleObject, StrategySpecification


def _spec(risk_rules=()):
    return StrategySpecification(
        paper_id=uuid.uuid4(), extracted_by=ExtractionMethod.LLM_ASSISTED,
        completeness_class=CompletenessClass.RESEARCH_ONLY,
        pillars={"risk_management": PillarData(present=bool(risk_rules), rules=list(risk_rules))},
    )


def _rule(rid="r1"):
    return RuleObject(rule_id=rid, description="d", provenance="explicit", source_ref="s")


def test_default_risk_rule_is_quantforge_added_and_uses_total_capital():
    rule = default_risk_rule(_spec(), 2.0)
    assert rule.provenance == ProvenanceLabel.QUANTFORGE_ADDED
    assert "2% of total capital" in rule.description
    assert "0.02 * total_capital" in rule.formula and "max(stop_price, trailing_stop)" in rule.formula
    assert "25% of capital" in rule.notes and "8% below the buy price" in rule.notes
    assert "from the buy point" in rule.description and "trailing stop is separate" in rule.description


def test_default_risk_rule_not_applied_when_paper_has_risk_rules():
    assert default_risk_rule(_spec([_rule()]), 2.0) is None
    assert risk_management_absent(_spec()) and not risk_management_absent(_spec([_rule()]))


def test_default_risk_pct_comes_from_config_and_is_validated(tmp_path):
    ok = tmp_path / "ok.json"
    ok.write_text(json.dumps({"defaults": {"risk_per_trade_pct": 1.5}}))
    assert load_default_risk_pct(ok) == 1.5
    for bad in ({}, {"defaults": {"risk_per_trade_pct": 0}}, {"defaults": {"risk_per_trade_pct": "2"}}):
        path = tmp_path / "bad.json"
        path.write_text(json.dumps(bad))
        with pytest.raises(ValueError, match="risk_per_trade_pct"):
            load_default_risk_pct(path)


def test_real_config_has_the_default():
    from pathlib import Path
    assert load_default_risk_pct(Path("config/strategy.json")) == 2.0


# --- relocation policy ---

def _p(*rules, present=True):
    return {"present": present, "rules": [
        {"rule_id": rid, "description": d, "provenance": "explicit", "source_ref": "s"}
        for rid, d in rules]}


def test_relocation_drops_stop_restatements_and_moves_cash_and_costs():
    pillars = {
        "exit": _p(("x1", "Close a position when price crosses below the trailing stop")),
        "risk_management": _p(
            ("r1", "Use a stop loss level that invalidates the trend"),
            ("r2", "Invest uninvested cash in 1-month Treasury bills"),
            ("r3", "Assume the borrowing cost equals the Treasury rate"),
        ),
    }
    audit = relocate_risk_rules(pillars)
    assert len(audit) == 3
    assert pillars["risk_management"]["rules"] == [] and pillars["risk_management"]["present"] is False
    assert [r["rule_id"] for r in pillars["portfolio"]["rules"]] == ["r2"]
    assert [r["rule_id"] for r in pillars["backtesting"]["rules"]] == ["r3"]
    assert len(pillars["exit"]["rules"]) == 1


def test_stop_rule_moves_to_exit_when_exit_has_none():
    pillars = {"exit": _p(("x1", "Rebalance monthly")),
               "risk_management": _p(("r1", "Close out when the lower band is crossed"))}
    relocate_risk_rules(pillars)
    assert [r["rule_id"] for r in pillars["exit"]["rules"]] == ["x1", "r1"]


def test_genuine_risk_limits_stay_in_risk_management():
    pillars = {"exit": _p(("x1", "Close below trailing stop")),
               "risk_management": _p(("r1", "Limit maximum drawdown to 20% of equity"))}
    assert relocate_risk_rules(pillars) == []
    assert len(pillars["risk_management"]["rules"]) == 1


# --- trailing stop is not a stop-loss from the buy point ---

from quantforge.strategy.defaults import is_entry_stop


@pytest.mark.parametrize("text,expected", [
    ("Use a stop loss of 5% below entry", True),
    ("Place an initial stop 2 ATR below the buy price", True),
    ("Set a hard stop on every position", True),
    ("Close a position when price crosses below the trailing stop", False),
    ("A trailing stop 10% below the highest price since entry", False),
    ("Use a stop loss level that invalidates the existence of an upward trend", False),
    ("Never update the stop downward from the entry price", False),
])
def test_is_entry_stop(text, expected):
    assert is_entry_stop(text) is expected


def test_entry_stop_recorded_in_exit_still_counts_as_the_papers_risk_management():
    spec = _spec()
    spec.pillars.exit = PillarData(present=True, rules=[RuleObject(
        rule_id="x", description="Stop loss of 3% below entry", provenance="explicit", source_ref="s")])
    assert default_risk_rule(spec, 2.0) is None


def test_trailing_stop_alone_still_gets_the_default():
    spec = _spec()
    spec.pillars.exit = PillarData(present=True, rules=[RuleObject(
        rule_id="x", description="Exit on the trailing stop", provenance="explicit", source_ref="s")])
    assert default_risk_rule(spec, 2.0) is not None


def test_entry_stop_stays_in_risk_management():
    pillars = {"exit": _p(("x1", "Close below the trailing stop")),
               "risk_management": _p(("r1", "Use a stop loss of 5% below entry"))}
    assert relocate_risk_rules(pillars) == []
    assert len(pillars["risk_management"]["rules"]) == 1
