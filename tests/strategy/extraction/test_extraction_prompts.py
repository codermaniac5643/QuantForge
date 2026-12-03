# tests/strategy/extraction/test_extraction_prompts.py
"""
Tests for Fix 2 (evidence-first instructions) and Fix 3 (backtest period
labeling rule) in the extraction prompt.

No LLM calls — these are content checks on the prompt strings.
"""

from __future__ import annotations

import pytest

from quantforge.llm.prompts.strategy.extraction import (
    SYSTEM_PROMPT,
    build_extraction_prompt,
)


# ---------------------------------------------------------------------------
# Fix 2 — Evidence-first rules in SYSTEM_PROMPT
# ---------------------------------------------------------------------------


def test_extraction_prompt_contains_evidence_first_instruction():
    """SYSTEM_PROMPT must include the evidence-first anchor phrase."""
    assert "Extract ONLY claims supported" in SYSTEM_PROMPT


def test_extraction_prompt_forbids_gap_filling():
    """SYSTEM_PROMPT must prohibit filling gaps with assumed defaults."""
    assert "assumed indicator defaults" in SYSTEM_PROMPT or \
           "standard trading practice" in SYSTEM_PROMPT


def test_extraction_prompt_requires_missing_parameter_note():
    """SYSTEM_PROMPT must instruct to record missing parameters in notes."""
    assert "Parameter not found" in SYSTEM_PROMPT


def test_extraction_prompt_requires_incomplete_formula_note():
    """SYSTEM_PROMPT must instruct to flag incomplete formulas."""
    assert "Formula incomplete" in SYSTEM_PROMPT


def test_extraction_prompt_requires_source_citation():
    """SYSTEM_PROMPT must require source citation for every rule."""
    assert "source location" in SYSTEM_PROMPT or \
           "section and page" in SYSTEM_PROMPT


def test_extraction_prompt_indicator_requirement_in_built_prompt():
    """build_extraction_prompt must include indicator parameter requirement."""
    prompt = build_extraction_prompt(
        group_name="entry_exit_regime",
        pillars_in_group=["entry_signal", "exit"],
        section_contents=[(0, "Introduction", "Some text about entry.", "clean")],
    )
    assert "INDICATOR PARAMETER REQUIREMENT" in prompt


def test_extraction_prompt_contains_indicator_lookback():
    """Indicator requirement block must mention lookback period."""
    prompt = build_extraction_prompt(
        group_name="entry_exit_regime",
        pillars_in_group=["entry_signal"],
        section_contents=[(0, "Methods", "ATR-based entry.", "clean")],
    )
    assert "Lookback period" in prompt or "lookback period" in prompt


# ---------------------------------------------------------------------------
# Fix 3 — Backtest period labeling rule in PILLAR_DEFINITIONS["backtesting"]
# ---------------------------------------------------------------------------


def test_backtesting_prompt_contains_period_labeling_rule():
    """Backtesting pillar prompt must include the period labeling instruction."""
    prompt = build_extraction_prompt(
        group_name="backtesting",
        pillars_in_group=["backtesting"],
        section_contents=[(0, "Data", "Data from 2000 to 2024.", "clean")],
    )
    assert "PERIOD LABELING RULE" in prompt
    assert "Extract each date range NEUTRALLY" in prompt


def test_backtesting_prompt_prohibits_invented_labels():
    """Backtesting prompt must prohibit labeling periods without evidence."""
    prompt = build_extraction_prompt(
        group_name="backtesting",
        pillars_in_group=["backtesting"],
        section_contents=[(0, "Results", "Backtest results.", "clean")],
    )
    assert "do NOT label" in prompt or "Do NOT label" in prompt


def test_backtesting_prompt_requires_split_label_note():
    """Backtesting prompt must specify split_label_requires_verification note."""
    prompt = build_extraction_prompt(
        group_name="backtesting",
        pillars_in_group=["backtesting"],
        section_contents=[(0, "Data", "Period data.", "missing")],
    )
    assert "split_label_requires_verification" in prompt


def test_backtesting_prompt_requests_neutral_period_extraction():
    """Backtesting prompt must ask for start/end date neutrally first."""
    prompt = build_extraction_prompt(
        group_name="backtesting",
        pillars_in_group=["backtesting"],
        section_contents=[(0, "Methods", "Data from Jan 2000 to Dec 2023.", "clean")],
    )
    assert "neutrally" in prompt or "NEUTRALLY" in prompt
