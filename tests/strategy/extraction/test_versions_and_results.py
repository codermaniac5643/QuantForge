"""Mixed strategy versions, missed result figures, and related false alarms. No LLM."""

import pytest

from quantforge.llm.prompts.strategy.extraction import SYSTEM_PROMPT, build_modifications_prompt
from quantforge.strategy.extraction.formulas import check_against_page_readings
from quantforge.strategy.extraction.guards import check_undefined_variables
from quantforge.strategy.extraction.postprocess import (
    find_competing_definitions, find_missing_information, relocate_risk_rules,
    result_figures_not_captured,
)


def rule(rid, description="A rule.", formula=None):
    return {"rule_id": rid, "description": description, "formula": formula}


def pillars(**named):
    return {name: {"present": True, "rules": rules} for name, rules in named.items()}


def test_one_quantity_with_two_formulas_is_reported():
    found = find_competing_definitions(pillars(position_sizing=[
        rule("s1", formula="Shares_t = AUM / Open"),
        rule("s2", formula="Sharest = AUM × min(4, a / b) / Open")]))
    assert len(found) == 1 and "2 different ways: s1 | s2" in found[0]


def test_the_same_formula_written_twice_and_different_quantities_are_quiet():
    assert find_competing_definitions(pillars(
        entry_signal=[rule("e1", formula="U_t = a + b"), rule("e2", formula="Ut = a + b")],
        exit=[rule("x1", formula="Long_t = max(a, b)\nShort_t = min(a, b)")])) == []


def test_a_trading_rule_naming_an_earlier_version_is_reported_but_not_backtesting_ones():
    found = find_competing_definitions(pillars(
        exit=[rule("x1", "Use the base-model stop.")],
        backtesting=[rule("b1", "Compare the variants.")]))
    assert len(found) == 1 and found[0].startswith("x1 ")


@pytest.mark.parametrize("text, results, expected", [
    ("Table 1: IRR Vol MDD", [{"metric": "sharpe_ratio"}], 1),
    ("The maximum drawdown is 25%.", [{"metric": "max_drawdown"}], 0),
    ("MDD and Sharpe ratio", [], 2),
    ("Nothing here.", [], 0),
])
def test_missing_result_figures(text, results, expected):
    assert len(result_figures_not_captured(text, results)) == expected


def test_a_value_stated_with_of_counts_and_side_labels_are_not_variables():
    data = pillars(entry_signal=[rule("e", formula="Band = Open × (1 + VM × s)")],
                   exit=[rule("x", formula="Long Stop = max(a, b)\nShort Stop = min(a, b)")])
    undefined = {v for f in check_undefined_variables(data) for v in f.undefined_variables}
    assert "Short" not in undefined and "VM" in undefined
    notes = find_missing_information(data, "The strategies employ a VM of 1.")
    assert not any("VM" in m for ms in notes.values() for m in ms)


@pytest.mark.parametrize("text", ["Close it as soon as the price crosses the band.",
                                  "Close positions at market close on a crossover."])
def test_closing_rules_in_risk_management_are_recognised_as_exits(text):
    data = pillars(risk_management=[rule("r", text)], exit=[rule("x", "Trailing stop at the band.")])
    assert "dropped" in relocate_risk_rules(data)[0]


def test_close_price_wording_is_not_an_exit():
    data = pillars(risk_management=[rule("r", "Limit risk using the close price of the position size.")],
                   exit=[])
    assert relocate_risk_rules(data) == []


def test_a_formula_held_inside_a_rule_is_not_reported_missing_but_is_not_verified():
    readings = [{"page": 7, "formula": "U_{t} = a + b"}, {"page": 7, "formula": "Z = q"}]
    matched, unused = check_against_page_readings(
        iter([rule("e", formula="Ut = a + b\nLt = a - b")]), readings)
    assert matched == [] and unused == ["p.7: Z = q"]


def test_prompts_say_which_stage_is_the_strategy():
    assert "final version is the base strategy" in SYSTEM_PROMPT
    prompt = build_modifications_prompt.__code__.co_consts
    assert any("earlier, simpler stage" in str(c) for c in prompt)
