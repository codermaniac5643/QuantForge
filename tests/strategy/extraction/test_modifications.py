# tests/strategy/extraction/test_modifications.py

import json
import uuid
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import ValidationError

from quantforge.llm.budget import BudgetExhaustedError, BudgetManager
from quantforge.llm.provider import LLMResponse
from quantforge.strategy.extraction.chunker import FormulaQuality, Section
from quantforge.strategy.extraction.extractor import extract_modifications
from quantforge.strategy.extraction.pipeline import (
    ExtractionConfig,
    _build_modifications,
    run_extraction_pipeline,
)
from quantforge.strategy.models.enums import CompletenessClass, ExtractionMethod
from quantforge.strategy.models.spec import ModificationObject, StrategySpecification

GOOD_MOD = {
    "modification_id": "mod_1",
    "title": "Fallback strategy",
    "description": "Stay invested on all-zero signal days.",
    "affected_pillars": ["portfolio"],
    "rules": [{
        "rule_id": "mod_1_1",
        "description": "Use equal weight when all signals are zero.",
        "provenance": "explicit",
        "source_ref": "Section 4.1, p.5",
    }],
    "source_ref": "Section 4.1, p.5",
    "reported_outcome": "Failed to generalise beyond validation data.",
}


def _resp(data) -> LLMResponse:
    return LLMResponse(
        content=data if isinstance(data, str) else json.dumps(data),
        model="m", input_tokens=100, output_tokens=50, total_tokens=150,
    )


def _budget(*responses, max_spend=10.0) -> BudgetManager:
    provider = MagicMock()
    provider.model = "m"
    provider.complete = AsyncMock(side_effect=list(responses))
    return BudgetManager(provider=provider, max_spend_usd=max_spend,
                         warn_at_usd=max_spend, enabled=True, max_calls_per_paper=20)


def _sections():
    return {
        1: Section(1, "4.1 Fallback Strategy", "[page 5]\n" + "text " * 60,
                   FormulaQuality.MISSING),
    }


# --- model ---

def test_modification_rejects_quantforge_added_rules():
    bad = {**GOOD_MOD, "rules": [{**GOOD_MOD["rules"][0], "provenance": "quantforge_added"}]}
    with pytest.raises(ValidationError, match="quantforge_added"):
        ModificationObject(**bad)


def test_modification_rejects_unknown_pillar():
    with pytest.raises(ValidationError, match="unknown pillar"):
        ModificationObject(**{**GOOD_MOD, "affected_pillars": ["alpha_generation"]})


def test_modification_inferred_rule_needs_evidence():
    bad = {**GOOD_MOD, "rules": [{**GOOD_MOD["rules"][0], "provenance": "inferred"}]}
    with pytest.raises(ValidationError, match="evidence"):
        ModificationObject(**bad)


def test_iter_rules_includes_modification_rules():
    spec = StrategySpecification(
        paper_id=uuid.uuid4(),
        extracted_by=ExtractionMethod.LLM_ASSISTED,
        completeness_class=CompletenessClass.RESEARCH_ONLY,
        modifications=[ModificationObject(**GOOD_MOD)],
    )
    assert [(loc, r.rule_id) for loc, r in spec.iter_rules()] == [
        ("modifications/mod_1", "mod_1_1")
    ]


def test_build_modifications_reports_dropped_entries():
    built, dropped = _build_modifications([GOOD_MOD, {"modification_id": "mod_2"}])
    assert [m.modification_id for m in built] == ["mod_1"]
    assert len(dropped) == 1 and dropped[0].startswith("mod_2")


# --- extractor ---

@pytest.mark.asyncio
async def test_extract_modifications_success():
    budget = _budget(_resp({"modifications": [GOOD_MOD]}))
    mods, tin, tout, err = await extract_modifications(
        {"modifications": [1]}, _sections(), budget)
    assert mods == [GOOD_MOD] and (tin, tout, err) == (100, 50, None)


@pytest.mark.asyncio
async def test_extract_modifications_no_routed_sections_makes_no_call():
    budget = _budget()
    mods, tin, tout, err = await extract_modifications({}, _sections(), budget)
    assert (mods, tin, tout, err) == ([], 0, 0, None)
    budget._provider.complete.assert_not_called()


@pytest.mark.asyncio
async def test_extract_modifications_malformed_json_twice_returns_error():
    budget = _budget(_resp("not json"), _resp("still not json"))
    mods, _, _, err = await extract_modifications(
        {"modifications": [1]}, _sections(), budget)
    assert mods == [] and "Malformed JSON" in err


@pytest.mark.asyncio
async def test_extract_modifications_budget_exhausted_raises():
    budget = _budget(_resp({"modifications": []}), max_spend=0.0)
    with pytest.raises(BudgetExhaustedError):
        await extract_modifications({"modifications": [1]}, _sections(), budget)


# --- pipeline integration ---

HEADED_TEXT = """Front
--- Page 1 ---
Abstract
""" + "abstract words " * 20 + """
1
Introduction
""" + "intro words " * 30 + """
2
Strategy
""" + "base strategy words " * 30 + """
3
Modifications
""" + "we modify the strategy " * 30 + """
"""

ROUTING = {
    "routing_map": {"entry_signal": [2], "modifications": [3]},
    "not_found": [],
}
VALIDATION = {
    "completeness_class": "research_only",
    "methodology_assessment": {
        "implementability": "research_only", "suitable_for_backtest": False,
        "primary_strength": "s", "primary_weakness": "w",
        "key_missing_components": [], "reason": "r",
    },
}


def _package(tmp_path):
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "metadata.json").write_text(json.dumps({"abstract": "abs"}))
    (pkg / "text.txt").write_text(HEADED_TEXT)
    (pkg / "sections.json").write_text("[]")  # forces use of re-segmentation
    return pkg


@pytest.mark.asyncio
async def test_pipeline_populates_modifications_and_records_segmentation(tmp_path):
    entry = {"entry_signal": {"present": True, "source_note": "s", "rules": []}}
    empty = {p: {"present": False, "rules": []} for p in
             ["asset_selection", "backtesting", "position_sizing",
              "risk_management", "portfolio", "market_regime",
              "market_eligibility", "exit"]}
    budget = _budget(
        _resp(ROUTING),
        _resp({**entry, **empty}),  # only group with routed pillars
        _resp({"modifications": [GOOD_MOD, {"modification_id": "mod_bad"}]}),
        _resp(VALIDATION),
    )
    result = await run_extraction_pipeline(
        paper_id=uuid.uuid4(), package_dir=_package(tmp_path),
        budget_manager=budget,
        config=ExtractionConfig(min_section_chars=50),
    )
    assert result.success
    assert result.segmentation == "text_headings"
    assert [m.modification_id for m in result.spec.modifications] == ["mod_1"]
    meta = result.spec.extraction_metadata
    assert meta["segmentation"] == "text_headings"
    assert len(meta["modifications_dropped"]) == 1
    assert "modifications" in result.extraction.completed_groups


@pytest.mark.asyncio
async def test_pipeline_modifications_failure_is_recorded_not_fatal(tmp_path):
    empty = {p: {"present": False, "rules": []} for p in
             ["asset_selection", "backtesting", "position_sizing",
              "risk_management", "portfolio", "market_regime",
              "market_eligibility", "exit", "entry_signal"]}
    budget = _budget(
        _resp(ROUTING), _resp(empty),
        _resp("bad"), _resp("bad"), _resp(VALIDATION),
    )
    result = await run_extraction_pipeline(
        paper_id=uuid.uuid4(), package_dir=_package(tmp_path),
        budget_manager=budget, config=ExtractionConfig(min_section_chars=50),
    )
    assert result.success
    assert result.spec.modifications == []
    assert "Malformed JSON" in result.spec.extraction_metadata["modifications_error"]


def test_missing_modification_source_ref_is_derived_from_rule_refs():
    no_ref = {k: v for k, v in GOOD_MOD.items() if k != "source_ref"}
    built, dropped = _build_modifications([no_ref])
    assert dropped == [] and built[0].source_ref == "Section 4.1, p.5"


def test_missing_source_ref_without_rule_refs_is_dropped_and_reported():
    bare = {k: v for k, v in GOOD_MOD.items() if k not in ("source_ref", "rules")}
    built, dropped = _build_modifications([bare])
    assert built == [] and "source_ref" in dropped[0]


# --- base pillars exclude modification-only chapters ---

def _sec(i, heading):
    return Section(i, heading, "x" * 300, FormulaQuality.MISSING)


def test_modification_only_chapters_are_excluded_but_mixed_chapters_kept():
    from quantforge.strategy.extraction.pipeline import modification_only_sections
    sections = [
        _sec(0, "Abstract"), _sec(1, "3.1.1 Entry Criteria"),
        _sec(2, "3.2 Areas for Improvement"),
        _sec(3, "4.1 Fallback"), _sec(4, "4.2 Momentum"), _sec(5, "5 Results"),
    ]
    routing_map = {"modifications": [2, 3, 4, 5]}
    # chapter 3 has 3.1.1 outside modifications -> kept; 4.x and 5 excluded
    assert modification_only_sections(sections, routing_map) == {3, 4, 5}


def test_unnumbered_sections_never_excluded():
    from quantforge.strategy.extraction.pipeline import modification_only_sections
    sections = [_sec(0, "Abstract"), _sec(1, "Methods")]
    assert modification_only_sections(sections, {"modifications": [0, 1]}) == set()


def test_rule_object_joins_list_valued_text_fields():
    from quantforge.strategy.models.spec import RuleObject
    rule = RuleObject(rule_id="r", description="d", provenance="explicit",
                      source_ref="s", data_inputs=["CRSP dsp500list", "CRSP dsf"])
    assert rule.data_inputs == "CRSP dsp500list; CRSP dsf"


@pytest.mark.asyncio
async def test_modifications_call_sees_base_rules_and_returns_results():
    budget = MagicMock()
    response = MagicMock(input_tokens=1, output_tokens=1, content=json.dumps({
        "modifications": [], "reported_results": [{"metric": "irr", "value": "41.6%"}],
    }))
    budget.call = AsyncMock(return_value=response)
    results: list[dict] = []
    await extract_modifications(
        {"modifications": [1]}, _sections(), budget,
        base_rules=["risk_management: Stop at 10% ATR"], reported_results=results,
    )
    assert results == [{"metric": "irr", "value": "41.6%"}]
    assert "Stop at 10% ATR" in budget.call.call_args.kwargs["request"].prompt


def test_repeated_result_keeps_the_dated_copy():
    from quantforge.strategy.extraction.pipeline import _build_reported_results

    base = {"metric": "irr", "value": "3.2%", "subject": "ORB Base",
            "provenance": "explicit", "source_ref": "Section 4, p.17"}
    built, dropped = _build_reported_results(
        [base, {**base, "period": "2016 to 2023"}, {**base, "period": "2005"}, base])
    assert [r.period for r in built] == ["2016 to 2023", "2005"] and not dropped
