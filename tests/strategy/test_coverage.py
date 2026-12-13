"""The plain account of what an extraction found and what it did not."""

from __future__ import annotations

from quantforge.strategy.coverage import coverage_report
from quantforge.strategy.models.enums import MissingAction, MissingImpact
from quantforge.strategy.models.spec import MissingComponent, PillarData, StrategyPillars
from tests.strategy.test_review import _make_good_spec, _make_rule


def test_every_part_is_listed_in_order_with_what_it_is():
    report = coverage_report(_make_good_spec())
    assert [p["pillar"] for p in report["parts"]][:4] == ["market_regime", "market_eligibility", "asset_selection", "entry_signal"]
    assert len(report["parts"]) == 9
    assert all(p["meaning"] and p["label"] for p in report["parts"])


def test_found_and_not_found_are_counted_and_worded():
    report = coverage_report(_make_good_spec())
    assert (report["found"], report["partial"], report["not_found"]) == (1, 0, 8)
    assert report["headline"] == "The paper gives 1 of 9 parts in full and nothing for 8."
    entry = next(p for p in report["parts"] if p["pillar"] == "entry_signal")
    assert entry["state"] == "found" and entry["rules"] == 1 and entry["for_a_backtest"] is None
    assert entry["rules_by_source"]["explicit"] == 1


def test_a_missing_part_says_what_it_means_for_a_backtest():
    report = coverage_report(_make_good_spec())
    exit_ = next(p for p in report["parts"] if p["pillar"] == "exit")
    assert exit_["state"] == "not_found"
    assert "exit rule" in exit_["for_a_backtest"]
    assert exit_["impact"] == "moderate" and exit_["implication"] == "Cannot implement without it."
    assert exit_["needs_your_decision"] is True and exit_["blocks_backtest"] is False
    assert "exit" in report["needs_your_decision"] and report["blocks_backtest"] == []


def test_a_part_the_paper_says_blocks_the_backtest_is_listed_as_a_blocker():
    spec = _make_good_spec()
    spec.missing_components = [
        MissingComponent(pillar="exit", status="absent", impact=MissingImpact.CRITICAL, description="No exit.",
                         implication="Positions never close.", recommended_action=MissingAction.BLOCKS_IMPLEMENTATION)]
    report = coverage_report(spec)
    assert report["blocks_backtest"] == ["exit"]
    assert next(p for p in report["parts"] if p["pillar"] == "exit")["what_is_missing"] == "No exit."


def test_partial_parts_and_notes_are_carried_through():
    spec = _make_good_spec()
    spec.component_coverage.position_sizing = type(spec.component_coverage.entry_signal)("partial")
    spec.pillars = StrategyPillars(
        entry_signal=PillarData(present=True, source_note="Section 3.1", rules=[_make_rule()]),
        position_sizing=PillarData(present="partial", missing_note="Target volatility is never stated.", rules=[]))
    report = coverage_report(spec)
    sizing = next(p for p in report["parts"] if p["pillar"] == "position_sizing")
    assert sizing["state"] == "partial" and sizing["what_is_missing"] == "Target volatility is never stated."
    assert next(p for p in report["parts"] if p["pillar"] == "entry_signal")["where_found"] == "Section 3.1"
    assert report["partial"] == 1 and "1 in part" in report["headline"]
