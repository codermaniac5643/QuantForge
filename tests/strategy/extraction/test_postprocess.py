# tests/strategy/extraction/test_postprocess.py

from quantforge.strategy.extraction.chunker import FormulaQuality, Section
from quantforge.strategy.extraction.pipeline import (
    _apply_core_gaps,
    modification_only_sections,
)
from quantforge.strategy.extraction.postprocess import (
    demote_prose_formulas,
    apply_missing_information,
    core_missing_summary,
    dedupe_pillars,
    find_missing_information,
    fix_source_refs,
    uniquify_rule_ids,
)
from quantforge.strategy.models.enums import Implementability
from quantforge.strategy.models.spec import (
    MethodologyAssessment,
    ModificationObject,
)


def rule(rid, desc="d", formula=None, ref="Section 3.1, p.4"):
    r = {"rule_id": rid, "description": desc, "provenance": "explicit", "source_ref": ref}
    if formula:
        r["formula"] = formula
    return r


def pillar(*rules, present=True):
    return {"present": present, "rules": list(rules)}


# --- dedupe ---

def test_dedupe_keeps_exit_over_risk_and_marks_emptied_pillar_absent():
    f = "LowerBand = max(DonchianDown, KeltnerDown)"
    pillars = {
        "exit": pillar(rule("exit_1", formula=f)),
        "risk_management": pillar(rule("risk_1", formula=f.replace(" ", ""))),
    }
    removed = dedupe_pillars(pillars)
    assert removed == ["risk_management/risk_1 duplicates exit/exit_1"]
    assert len(pillars["exit"]["rules"]) == 1
    assert pillars["risk_management"]["rules"] == []
    assert pillars["risk_management"]["present"] is False
    assert "exit" in pillars["risk_management"]["missing_note"]


def test_dedupe_leverage_cap_stays_in_position_sizing():
    cap = "sum(w) <= 200%"
    pillars = {
        "portfolio": pillar(rule("p_1", formula=cap), rule("p_2", desc="cash goes to T-bills")),
        "position_sizing": pillar(rule("s_1", formula=cap)),
    }
    dedupe_pillars(pillars)
    assert [r["rule_id"] for r in pillars["position_sizing"]["rules"]] == ["s_1"]
    assert [r["rule_id"] for r in pillars["portfolio"]["rules"]] == ["p_2"]


def test_dedupe_text_duplicates_without_formula():
    pillars = {
        "asset_selection": pillar(rule("a", desc="Stocks are removed from an industry portfolio upon CRSP delisting date")),
        "backtesting": pillar(rule("b", desc="Remove stocks from an industry portfolio upon their CRSP delisting date")),
    }
    assert len(dedupe_pillars(pillars)) == 1


def test_dedupe_keeps_different_rules_and_same_pillar_twins():
    f = "x = a + b + c"
    pillars = {
        "entry_signal": pillar(rule("e1", formula=f), rule("e2", formula=f)),
        "exit": pillar(rule("x1", formula="y = a - b - c")),
    }
    assert dedupe_pillars(pillars) == []


# --- unique ids ---

def test_uniquify_prefixes_later_collisions_only():
    pillars = {
        "asset_selection": pillar(rule("universe_1")),
        "backtesting": pillar(rule("universe_1"), rule("period_1")),
    }
    renames = uniquify_rule_ids(pillars)
    assert renames == ["backtesting/universe_1 -> backtesting.universe_1"]
    assert pillars["asset_selection"]["rules"][0]["rule_id"] == "universe_1"
    assert pillars["backtesting"]["rules"][0]["rule_id"] == "backtesting.universe_1"


# --- missing information ---

TEXT = "Entry uses EMA(P, n) and k. Table 1 shows results. Transaction costs matter."


def test_missing_parameters_costs_and_tables_are_recorded():
    pillars = {
        "entry_signal": pillar(rule("e", formula="Up = EMA(P, n) + 1.4 * k * Pt,j")),
        "backtesting": pillar(rule("b")),
    }
    found = find_missing_information(pillars, TEXT)
    assert "k, n" in found["entry_signal"][0]
    assert any("no cost rate" in m for m in found["backtesting"])
    assert any("Table 1" in m for m in found["backtesting"])


def test_parameter_with_stated_value_is_not_missing():
    pillars = {"entry_signal": pillar(rule("e", formula="Up = EMA(P, n)"))}
    assert "entry_signal" not in find_missing_information(pillars, "we set n = 20 days")


def test_costs_not_mentioned_at_all():
    pillars = {"backtesting": pillar(rule("b"))}
    found = find_missing_information(pillars, "nothing relevant")
    assert "not mentioned" in found["backtesting"][0]


def test_apply_marks_pillar_partial_and_appends_note():
    pillars = {"entry_signal": pillar(rule("e"))}
    apply_missing_information(pillars, {"entry_signal": ["Parameter value not stated in the paper: n."]})
    assert pillars["entry_signal"]["present"] == "partial"
    assert "n." in pillars["entry_signal"]["missing_note"]
    apply_missing_information(pillars, {"entry_signal": ["Parameter value not stated in the paper: n."]})
    assert pillars["entry_signal"]["missing_note"].count("not stated") == 1


def test_absent_pillar_stays_absent():
    pillars = {"exit": {"present": False, "rules": []}}
    apply_missing_information(pillars, {"exit": ["x"]})
    assert pillars["exit"]["present"] is False


def test_core_gap_summary_and_assessment_downgrade():
    gaps = core_missing_summary({
        "entry_signal": ["Parameter value not stated in the paper: k, n."],
        "backtesting": ["Transaction costs are not mentioned in the paper."],
    })
    assert gaps == ["entry_signal: k, n"]
    ma = MethodologyAssessment(
        implementability=Implementability.DIRECTLY_IMPLEMENTABLE,
        suitable_for_backtest=True, primary_strength="s", primary_weakness="w", reason="r")
    out = _apply_core_gaps(ma, gaps)
    assert out.implementability == Implementability.REQUIRES_ADDITIONS
    assert out.key_missing_components == ["entry_signal: k, n"]
    assert _apply_core_gaps(None, gaps) is None


# --- citations ---

def sec(i, heading, content):
    return Section(i, heading, content, FormulaQuality.MISSING)


SECTIONS = [
    sec(0, "3.1.3 Exit Criteria", "[page 4]\nA position is closed when price falls below the trailing stop."),
    sec(1, "3.2 Areas for Improvement", "[page 4]\nfiller words here\n[page 5]\n"
        "The original strategy allocates uninvested cash to one month Treasury bills."),
]


def test_ref_is_moved_to_the_section_and_page_containing_the_rule():
    r = rule("p3", desc="Uninvested cash is allocated to one month Treasury bills",
             ref="Section 3.1.3, p.4")
    changes = fix_source_refs([r], SECTIONS)
    assert r["source_ref"] == "Section 3.2, p.5"
    assert len(changes) == 1


def test_correct_ref_is_left_alone():
    r = rule("x", desc="A position is closed when price falls below the trailing stop",
             ref="Section 3.1.3, p.4")
    assert fix_source_refs([r], SECTIONS) == []
    assert r["source_ref"] == "Section 3.1.3, p.4"


def test_ref_without_section_or_with_no_segments_untouched():
    r = rule("x", ref="p.4")
    assert fix_source_refs([r], SECTIONS) == []
    assert fix_source_refs([rule("y")], []) == []


# --- results chapters excluded from base pillars ---

def test_results_chapter_excluded_when_modifications_exist():
    sections = [sec(0, "3.1 Entry", "x"), sec(1, "4.1 Fallback", "x"),
                sec(2, "5 Results", "x"), sec(3, "Abstract", "x")]
    assert modification_only_sections(sections, {"modifications": [1]}) == {1, 2}
    assert modification_only_sections(sections, {}) == set()


# --- modification schema ---

def test_modification_parameters_and_rationale_coerce_to_text():
    mod = ModificationObject(
        modification_id="mod_1", title="t", description="d", source_ref="Section 4.1, p.5",
        rationale="vol estimates are unstable",
        parameters=[{"name": "MA window", "value": [20, 100]},
                    {"name": "top", "value": 10, "source_ref": "Section 4.2"}],
    )
    assert mod.parameters[0].value == "20; 100"
    assert mod.parameters[1].value == "10"
    assert mod.rationale


# --- validator leakage filter ---

import json
from unittest.mock import AsyncMock, MagicMock

import pytest

from quantforge.llm.budget import BudgetManager
from quantforge.llm.provider import LLMResponse
from quantforge.strategy.extraction.validator import validate_extraction


@pytest.mark.asyncio
async def test_validator_drops_non_move_leakage_and_gets_verified_facts():
    payload = {
        "completeness_class": "complete_strategy",
        "methodology_assessment": {
            "implementability": "requires_additions", "suitable_for_backtest": True,
            "primary_strength": "s", "primary_weakness": "w",
            "key_missing_components": [], "reason": "r"},
        "leakage_findings": [
            {"found_in_pillar": "entry_signal", "rule_id": "e4",
             "should_be_in_pillar": "entry_signal", "reason": "same"},
            {"found_in_pillar": "exit", "rule_id": "x1",
             "should_be_in_pillar": "entry_signal", "reason": "moved"},
        ],
    }
    provider = MagicMock()
    provider.model = "m"
    provider.complete = AsyncMock(return_value=LLMResponse(
        content=json.dumps(payload), model="m", input_tokens=1, output_tokens=1, total_tokens=2))
    budget = BudgetManager(provider=provider, max_spend_usd=10.0, warn_at_usd=10.0,
                           enabled=True, max_calls_per_paper=20)
    result = await validate_extraction(
        {}, [], [], budget, verified_facts=["entry_signal: Parameter value not stated in the paper: n."])
    assert [f.rule_id for f in result.leakage_findings] == ["x1"]
    sent = provider.complete.call_args[0][0].prompt
    assert "VERIFIED FACTS" in sent and "not stated in the paper: n" in sent


def test_dedupe_ignores_trailing_punctuation_and_minus_sign_variants():
    pillars = {
        "exit": pillar(rule("x", formula="K = EMA(P, n) −1.4 · k,")),
        "risk_management": pillar(rule("r", formula="K = EMA(P,n) -1.4 · k.")),
    }
    assert len(dedupe_pillars(pillars)) == 1


def test_dedupe_ignores_latex_delimiters_and_literal_escapes():
    pillars = {
        "exit": pillar(rule("x", formula="LowerBand = max DonchianDown(40)")),
        "risk_management": pillar(rule("r", formula="LowerBand = max \\(\\n\\tDonchianDown(40)\\)")),
    }
    assert len(dedupe_pillars(pillars)) == 1


def test_symbol_defined_by_a_formula_is_not_a_missing_parameter():
    pillars = {"position_sizing": pillar(
        rule("s1", formula="w∗ j,t = wvt j,t / Exposure × 200%"))}
    found = find_missing_information(pillars, "no values here")
    assert not any("w" in m.split(":")[-1].split(",") for m in found.get("position_sizing", [])
                   if "Parameter value" in m)


# --- extraction robustness ---

from quantforge.strategy.extraction.extractor import _empty_pillar, _parse_extraction_response


def test_parser_accepts_raw_control_characters_inside_strings():
    raw = '{"entry_signal": {"present": true, "rules": [{"formula": "a =\\n\\tb"}]}}'.replace("\\n\\t", "\n\t")
    assert _parse_extraction_response(raw)["entry_signal"]["present"] is True


def test_failed_group_note_does_not_read_like_a_finding():
    note = _empty_pillar("exit", failure="Malformed JSON")["missing_note"]
    assert "FAILED" in note and "not a finding" in note
    assert "router" in _empty_pillar("exit")["missing_note"]


# --- regression: size-guard parts must not hide the start of a section ---

import uuid as _uuid

from quantforge.strategy.extraction.pipeline import ExtractionConfig, run_extraction_pipeline
from tests.strategy.extraction.test_modifications import VALIDATION, _budget, _package, _resp


@pytest.mark.asyncio
async def test_extraction_prompt_contains_every_part_of_an_oversized_section(tmp_path):
    pkg = _package(tmp_path)
    text = (pkg / "text.txt").read_text()
    text = text.replace("base strategy words " * 30,
                        "EARLYMARK " + "filler words " * 400 + " LATEMARK")
    (pkg / "text.txt").write_text(text)
    empty = {p: {"present": False, "rules": []} for p in
             ["asset_selection", "backtesting", "position_sizing", "risk_management",
              "portfolio", "market_regime", "market_eligibility", "exit", "entry_signal"]}
    routing = {"routing_map": {"entry_signal": [3], "modifications": [4]}, "not_found": []}
    budget = _budget(_resp(routing), _resp(empty), _resp({"modifications": []}), _resp(VALIDATION))
    await run_extraction_pipeline(
        paper_id=_uuid.uuid4(), package_dir=pkg, budget_manager=budget,
        config=ExtractionConfig(min_section_chars=50, max_section_tokens=200),
    )
    prompts = [c[0][0].prompt for c in budget._provider.complete.call_args_list]
    group_prompt = prompts[1]
    assert "EARLYMARK" in group_prompt and "LATEMARK" in group_prompt


# --- equation coverage ---

from quantforge.strategy.extraction.postprocess import equations_not_captured, find_numbered_equations

EQ_TEXT = """The upper band is defined as
KeltnerUpt,j(n, k) = EMA(Price, n) + 1.4 × k
(3)
We use a lookback of 20 days for the upper band and this is just prose words here.
DonchianUpt,j(n) = max {Pricet,j, Pricet−1,j}
(5)
Prose with a figure reference (2) inline is not an equation.
"""


def test_numbered_equations_are_found_and_prose_is_ignored():
    eqs = find_numbered_equations(EQ_TEXT)
    assert sorted(eqs) == [3, 5]
    assert "KeltnerUpt" in eqs[3]


def test_uncaptured_equations_are_reported_and_captured_ones_are_not():
    rules = [{"formula": "KeltnerUpt,j(n, k) = EMA(Price, n) + 1.4 × k"}]
    missed = equations_not_captured(EQ_TEXT, rules)
    assert len(missed) == 1 and missed[0].startswith("Eq 5")
    assert equations_not_captured(EQ_TEXT, rules + [{"formula": "DonchianUpt,j(n) = max {Pricet,j}"}]) == []


# --- bounded retry for skipped equations ---

EQ_ROUTING = {"routing_map": {"entry_signal": [3], "modifications": [4]}, "not_found": []}
EMPTY_GROUP = {p: {"present": False, "rules": []} for p in
               ["asset_selection", "backtesting", "position_sizing", "risk_management",
                "portfolio", "market_regime", "market_eligibility", "exit"]}


def _entry(formula):
    return {"entry_signal": {"present": True, "source_note": "s", "rules": [{
        "rule_id": "entry_1", "description": "Enter on band cross", "provenance": "explicit",
        "source_ref": "Section 2, p.1", "formula": formula}]}}


def _eq_package(tmp_path):
    pkg = _package(tmp_path)
    text = (pkg / "text.txt").read_text().replace(
        "base strategy words " * 30,
        "The band is\nKeltnerUpt = EMA(Price, n) + 1.4 * k\n(3)\n" + "base strategy words " * 20)
    (pkg / "text.txt").write_text(text)
    return pkg


async def _run(tmp_path, responses, **config):
    budget = _budget(*responses)
    result = await run_extraction_pipeline(
        paper_id=_uuid.uuid4(), package_dir=_eq_package(tmp_path), budget_manager=budget,
        config=ExtractionConfig(min_section_chars=50, **config))
    prompts = [c[0][0].prompt for c in budget._provider.complete.call_args_list]
    return result, prompts


@pytest.mark.asyncio
async def test_retry_runs_once_and_is_accepted_when_it_captures_the_equation(tmp_path):
    first = {**_entry("x = 1"), **EMPTY_GROUP}
    second = {**_entry("KeltnerUpt = EMA(Price, n) + 1.4 * k"), **EMPTY_GROUP}
    result, prompts = await _run(tmp_path, [
        _resp(EQ_ROUTING), _resp(first), _resp({"modifications": []}),
        _resp(second), _resp(VALIDATION)])
    assert result.success
    retry = result.spec.extraction_metadata["equation_retry"]
    assert retry["missed_before"] == 1 and retry["missed_after"] == 0
    assert retry["groups"] == [{"group": "entry_exit_regime", "accepted": True, "rules_added": 1}]
    assert "RETRY" in prompts[3] and "KeltnerUpt" in prompts[3]
    formulas = [r.formula for r in result.spec.pillars.entry_signal.rules]
    assert formulas[0] == "x = 1" and formulas[1].startswith("KeltnerUpt")   # added, not replaced
    assert "equations_not_captured" not in result.spec.extraction_metadata


@pytest.mark.asyncio
async def test_retry_that_does_not_help_keeps_the_original(tmp_path):
    first = {**_entry("x = 1"), **EMPTY_GROUP}
    worse = {**_entry("y = 2"), **EMPTY_GROUP}
    result, _ = await _run(tmp_path, [
        _resp(EQ_ROUTING), _resp(first), _resp({"modifications": []}),
        _resp(worse), _resp(VALIDATION)])
    retry = result.spec.extraction_metadata["equation_retry"]
    assert retry["groups"][0]["accepted"] is False
    assert result.spec.pillars.entry_signal.rules[0].formula == "x = 1"
    assert len(result.spec.extraction_metadata["equations_not_captured"]) == 1


@pytest.mark.asyncio
async def test_retry_disabled_by_config_makes_no_extra_call(tmp_path):
    first = {**_entry("x = 1"), **EMPTY_GROUP}
    result, prompts = await _run(tmp_path, [
        _resp(EQ_ROUTING), _resp(first), _resp({"modifications": []}), _resp(VALIDATION)],
        retry_missed_equations=False)
    assert len(prompts) == 4 and "equation_retry" not in result.spec.extraction_metadata


def test_dedupe_ignores_latex_sizing_commands():
    pillars = {
        "exit": pillar(rule("x", formula="LowerBand = max \\bigl( Down(40), KDown(40, 2) \\bigr)")),
        "risk_management": pillar(rule("r", formula="LowerBand = max ( Down(40), KDown(40, 2) )")),
    }
    assert len(dedupe_pillars(pillars)) == 1


def test_citation_is_not_moved_when_the_cited_section_contains_the_rule():
    secs = [
        sec(0, "3.1 Entry", "[page 7]\nThe Keltner lower band is EMA minus 1.4 times k times the average"),
        sec(1, "3.2.1 Exit", "[page 10]\nThe Keltner lower band is EMA minus 1.4 times k times the average "
            "of absolute changes and the stop"),
    ]
    r = rule("e3", desc="Keltner lower band is EMA minus 1.4 times k times average", ref="Section 3.1, p.7")
    assert fix_source_refs([r], secs) == [] and r["source_ref"] == "Section 3.1, p.7"


def test_page_inside_the_sections_span_is_left_alone():
    secs = [sec(0, "3.1 Entry", "[page 7]\nalpha beta gamma delta\n[page 8]\nepsilon zeta eta theta")]
    r = rule("e", desc="epsilon zeta eta theta", ref="Section 3.1, p.7")
    assert fix_source_refs([r], secs) == []


from quantforge.strategy.extraction.postprocess import sanitize_formulas


def test_sanitize_formulas_repairs_glyph_debris_and_drops_equation_number():
    pillars = {"exit": pillar(rule("x", formula="LowerBand = max\x10Down(40), KDown(40, 2)\x11 (11)"))}
    assert sanitize_formulas(pillars) == 1
    assert pillars["exit"]["rules"][0]["formula"] == "LowerBand = max(Down(40), KDown(40, 2))"
    assert sanitize_formulas(pillars) == 0


def test_dedupe_matches_formulas_that_differ_only_in_glyphs_and_equation_numbers():
    pillars = {
        "exit": pillar(rule("x", formula="L = max(Down(40), K(40, 2)) (11)")),
        "risk_management": pillar(rule("r", formula="L = max\x10Down(40), K(40, 2)\x11")),
    }
    assert len(dedupe_pillars(pillars)) == 1


@pytest.mark.asyncio
async def test_key_missing_components_drop_pillars_that_have_rules(tmp_path):
    payload = {**VALIDATION, "methodology_assessment": {
        **VALIDATION["methodology_assessment"],
        "key_missing_components": ["entry_signal", "exit"]}}
    first = {**_entry("KeltnerUpt = EMA(Price, n) + 1.4 * k"), **EMPTY_GROUP}
    result, _ = await _run(tmp_path, [
        _resp(EQ_ROUTING), _resp(first), _resp({"modifications": []}), _resp(payload)])
    missing = result.spec.methodology_assessment.key_missing_components
    assert "exit" in missing and "entry_signal" not in missing


# --- reported results ---

from pydantic import ValidationError

from quantforge.llm.prompts.strategy.extraction import build_extraction_prompt
from quantforge.strategy.extraction.pipeline import _build_reported_results
from quantforge.strategy.models.spec import ReportedResult

RESULT = {"metric": "sharpe_ratio", "value": 1.39, "subject": "Timing Industry",
          "provenance": "explicit", "source_ref": "Section 4, p.14"}


def test_reported_results_are_built_deduplicated_and_invalid_ones_listed():
    built, dropped = _build_reported_results([RESULT, dict(RESULT), {"metric": "x"}])
    assert [(r.value, r.period) for r in built] == [("1.39", None)]
    assert len(dropped) == 1


def test_reported_result_cannot_be_quantforge_added_or_unevidenced_inference():
    for provenance in ("quantforge_added", "inferred"):
        with pytest.raises(ValidationError):
            ReportedResult(**{**RESULT, "provenance": provenance})


def test_only_the_backtesting_group_is_asked_for_reported_results():
    assert "reported_results" in build_extraction_prompt("backtesting", ["backtesting"], [])
    assert "reported_results" not in build_extraction_prompt("g", ["exit"], [])


@pytest.mark.asyncio
async def test_pipeline_puts_reported_results_in_the_spec(tmp_path):
    routing = {"routing_map": {"backtesting": [3], "modifications": [4]}, "not_found": []}
    group = {"backtesting": {"present": True, "rules": []}, "reported_results": [RESULT]}
    others = {p: {"present": False, "rules": []} for p in
              ["asset_selection", "entry_signal", "position_sizing", "risk_management",
               "portfolio", "market_regime", "market_eligibility", "exit"]}
    budget = _budget(_resp(routing), _resp({**group, **others}), _resp({"modifications": []}), _resp(VALIDATION))
    result = await run_extraction_pipeline(
        paper_id=_uuid.uuid4(), package_dir=_package(tmp_path), budget_manager=budget,
        config=ExtractionConfig(min_section_chars=50, retry_missed_equations=False))
    assert [r.metric for r in result.spec.reported_results] == ["sharpe_ratio"]


@pytest.mark.asyncio
async def test_retry_does_not_add_rules_that_cover_nothing(tmp_path):
    first = {**_entry("x = 1"), **EMPTY_GROUP}
    second = {**_entry("KeltnerUpt = EMA(Price, n) + 1.4 * k"), **EMPTY_GROUP}
    second["exit"] = {"present": True, "rules": [{
        "rule_id": "exit_9", "description": "Unrelated", "provenance": "explicit",
        "source_ref": "s", "formula": "z = 3"}]}
    result, _ = await _run(tmp_path, [
        _resp(EQ_ROUTING), _resp(first), _resp({"modifications": []}),
        _resp(second), _resp(VALIDATION)])
    assert result.spec.pillars.exit.rules == []


@pytest.mark.asyncio
async def test_pillar_both_routed_and_not_found_is_still_extracted(tmp_path):
    routing = {"routing_map": {"entry_signal": [3], "modifications": [4]},
               "not_found": ["entry_signal"]}
    first = {**_entry("KeltnerUpt = EMA(Price, n) + 1.4 * k"), **EMPTY_GROUP}
    result, _ = await _run(tmp_path, [
        _resp(routing), _resp(first), _resp({"modifications": []}), _resp(VALIDATION)])
    assert len(result.spec.pillars.entry_signal.rules) == 1


def test_prose_in_formula_moves_to_notes():
    pillars = {"entry_signal": {"present": True, "rules": [
        {"rule_id": "e1", "description": "Enter long.",
         "formula": "As soon as Pricet,j >= UpperBandt−1,j the strategy initiates a long position."},
        {"rule_id": "e2", "description": "Weights.",
         "formula": "where σj,t is the 14-day volatility of the returns of asset j"},
    ]}}
    assert demote_prose_formulas(pillars) == ["e1", "e2"]
    rule = pillars["entry_signal"]["rules"][0]
    assert rule["formula"] is None
    assert rule["notes"].startswith("Paper wording: As soon as")
    assert find_missing_information(pillars, "text") == {}


@pytest.mark.parametrize("formula", [
    "UpperBandt,j = min\n(\nDonchianUpt,j(20), KeltnerUpt,j(20, 2)\n)",
    "KeltnerUpt,j(n, k) = EMA(Price, n) + 1.4 × k × 1\nn\nn−1\nX\ni=0\n|∆Pricet−i,j|",
    "PN\nj=1 wj,t ≤200%.",
    "x = max(min(abs(y), cap), floor)",
    r"\text{size of the open position} = r / s",
])
def test_real_formulas_are_kept(formula):
    pillars = {"exit": {"present": True, "rules": [{"rule_id": "x", "formula": formula}]}}
    assert demote_prose_formulas(pillars) == []
    assert pillars["exit"]["rules"][0]["formula"] == formula


def test_same_formula_written_with_and_without_script_marks_is_a_duplicate():
    pillars = {
        "position_sizing": {"present": True, "rules": [rule("s", formula="40% / σ_{t-1}")]},
        "backtesting": {"present": True, "rules": [rule("b", formula="40% / σt-1")]},
    }
    assert len(dedupe_pillars(pillars)) == 1
    assert pillars["backtesting"]["rules"] == []


def test_worked_example_moves_to_notes_and_per_share_cost_is_a_rate():
    from quantforge.strategy.extraction.postprocess import (
        demote_prose_formulas,
        find_missing_information,
    )

    pillars = {
        "exit": {"present": True, "rules": [
            {"rule_id": "x", "description": "Stop", "formula": "10% x $5 = $0.50"},
            {"rule_id": "y", "description": "Stop", "formula": "stop = entry − 0.1 × ATR"},
        ]},
        "backtesting": {"present": True, "rules": [{"rule_id": "c", "description": "Costs"}]},
    }
    assert demote_prose_formulas(pillars) == ["x"]
    assert pillars["exit"]["rules"][0]["notes"] == "Worked example: 10% x $5 = $0.50"
    found = find_missing_information(pillars, "We charge a commission of $0.0035 per share.")
    assert not any("cost rate" in m for m in found.get("backtesting", []))


def test_extension_copies_leave_the_base_pillar():
    from quantforge.strategy.extraction.postprocess import drop_extension_copies

    sections = [sec(8, "Step 3 - Allocation", "x"), sec(14, "Extension 3 - Weighting", "x")]
    pillars = {"position_sizing": pillar(
        rule("base", "Invest 20% in each asset class.", ref="Section 8, p.29"),
        rule("copy", "In the leveraged extension, invest twice as much in each asset class.",
             ref="Section 14, p.50"),
        rule("only_here", "Rebalance the portfolio monthly.", ref="Section 14, p.50"),
    )}
    mods = [{"rules": [
        rule("mod", "Apply leverage: invest twice as much in each asset class."),
    ]}]
    assert drop_extension_copies(pillars, mods, sections) == ["copy (repeats mod)"]
    assert [r["rule_id"] for r in pillars["position_sizing"]["rules"]] == ["base", "only_here"]


def test_complementary_exit_is_not_a_duplicate_of_the_entry_rule():
    from quantforge.strategy.extraction.postprocess import dedupe_pillars
    pillars = {
        "entry_signal": {"present": True, "rules": [{
            "rule_id": "entry_1",
            "description": "A market is held during the next month when its month-end close is above its ten-month simple moving average."}]},
        "exit": {"present": True, "rules": [{
            "rule_id": "exit_1",
            "description": "A market is held in cash during the next month when its month-end close is not above its ten-month simple moving average."}]},
    }
    assert dedupe_pillars(pillars) == []
    assert len(pillars["exit"]["rules"]) == 1
