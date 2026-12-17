# tests/strategy/extraction/test_router.py

import json
import pytest
from unittest.mock import AsyncMock, MagicMock

from quantforge.llm.budget import BudgetManager, BudgetExhaustedError
from quantforge.llm.provider import LLMResponse, LLMProviderError
from quantforge.strategy.extraction.chunker import Section, FormulaQuality
from quantforge.strategy.extraction.router import route_sections, RoutingResult


VALID_ROUTING_RESPONSE = {
    "routing_map": {
        "market_regime": [1, 2],
        "market_eligibility": [2],
        "asset_selection": [3],
        "entry_signal": [4, 5],
        "position_sizing": [5],
        "risk_management": [5, 6],
        "exit": [4, 6],
        "portfolio": [7],
        "backtesting": [8],
    },
    "not_found": [],
}


def make_sections(n: int = 9) -> list[Section]:
    return [
        Section(
            index=i,
            heading=f"Section {i}",
            content=f"Content of section {i} with enough text to pass filters. " * 5,
            formula_quality=FormulaQuality.CLEAN,
        )
        for i in range(1, n + 1)
    ]


def make_llm_response(data: dict) -> LLMResponse:
    return LLMResponse(
        content=json.dumps(data),
        model="anthropic/claude-3-haiku",
        input_tokens=300,
        output_tokens=150,
        total_tokens=450,
    )


def make_budget(response: LLMResponse) -> BudgetManager:
    provider = MagicMock()
    provider.model = "anthropic/claude-3-haiku"
    provider.complete = AsyncMock(return_value=response)
    return BudgetManager(
        provider=provider,
        max_spend_usd=5.0,
        warn_at_usd=3.0,
        enabled=True,
    )


# --- Happy path ---

@pytest.mark.asyncio
async def test_router_returns_routing_map():
    sections = make_sections()
    budget = make_budget(make_llm_response(VALID_ROUTING_RESPONSE))

    result = await route_sections(
        sections=sections,
        abstract="We study momentum strategies.",
        budget_manager=budget,
        paper_id="test-paper-1",
    )

    assert result.success
    assert "entry_signal" in result.routing_map
    assert 4 in result.routing_map["entry_signal"]


@pytest.mark.asyncio
async def test_router_records_token_counts():
    sections = make_sections()
    budget = make_budget(make_llm_response(VALID_ROUTING_RESPONSE))

    result = await route_sections(
        sections=sections,
        abstract="We study momentum strategies.",
        budget_manager=budget,
    )

    assert result.input_tokens == 300
    assert result.output_tokens == 150


@pytest.mark.asyncio
async def test_router_filters_nonexistent_indices():
    """Section indices returned by LLM that don't exist are silently removed."""
    response_with_bad_indices = {
        "routing_map": {
            "entry_signal": [4, 999],  # 999 doesn't exist
            "exit": [6],
            "market_regime": [],
            "market_eligibility": [],
            "asset_selection": [],
            "position_sizing": [],
            "risk_management": [],
            "portfolio": [],
            "backtesting": [],
        },
        "not_found": [],
    }
    sections = make_sections()
    budget = make_budget(make_llm_response(response_with_bad_indices))

    result = await route_sections(
        sections=sections,
        abstract="abstract",
        budget_manager=budget,
    )

    assert 999 not in result.routing_map.get("entry_signal", [])
    assert 4 in result.routing_map.get("entry_signal", [])


@pytest.mark.asyncio
async def test_router_moves_empty_pillars_to_not_found():
    """Pillars with no valid indices end up in not_found."""
    response = {
        "routing_map": {
            "entry_signal": [4],
            "market_regime": [],       # empty list
            "market_eligibility": [],
            "asset_selection": [],
            "position_sizing": [],
            "risk_management": [],
            "exit": [],
            "portfolio": [],
            "backtesting": [],
        },
        "not_found": [],
    }
    sections = make_sections()
    budget = make_budget(make_llm_response(response))

    result = await route_sections(
        sections=sections,
        abstract="abstract",
        budget_manager=budget,
    )

    assert "market_regime" in result.not_found


# --- No sections ---

@pytest.mark.asyncio
async def test_router_no_sections_returns_all_not_found():
    budget = make_budget(make_llm_response(VALID_ROUTING_RESPONSE))

    result = await route_sections(
        sections=[],
        abstract="abstract",
        budget_manager=budget,
    )

    assert not result.success
    assert len(result.not_found) == 9  # all pillars


# --- Malformed JSON retry ---

@pytest.mark.asyncio
async def test_router_retries_on_malformed_json():
    """Router retries once on malformed JSON then succeeds."""
    provider = MagicMock()
    provider.model = "anthropic/claude-3-haiku"

    good_response = LLMResponse(
        content=json.dumps(VALID_ROUTING_RESPONSE),
        model="anthropic/claude-3-haiku",
        input_tokens=300,
        output_tokens=150,
        total_tokens=450,
    )
    bad_response = LLMResponse(
        content="this is not json {{{",
        model="anthropic/claude-3-haiku",
        input_tokens=100,
        output_tokens=20,
        total_tokens=120,
    )
    provider.complete = AsyncMock(side_effect=[bad_response, good_response])

    budget = BudgetManager(
        provider=provider,
        max_spend_usd=5.0,
        warn_at_usd=3.0,
        enabled=True,
    )
    sections = make_sections()

    result = await route_sections(
        sections=sections,
        abstract="abstract",
        budget_manager=budget,
    )

    assert result.success
    assert "entry_signal" in result.routing_map


@pytest.mark.asyncio
async def test_router_marks_failed_after_two_bad_responses():
    """After two malformed responses, routing marks all pillars not_found."""
    provider = MagicMock()
    provider.model = "anthropic/claude-3-haiku"
    bad_response = LLMResponse(
        content="not json",
        model="anthropic/claude-3-haiku",
        input_tokens=100,
        output_tokens=10,
        total_tokens=110,
    )
    provider.complete = AsyncMock(return_value=bad_response)

    budget = BudgetManager(
        provider=provider,
        max_spend_usd=5.0,
        warn_at_usd=3.0,
        enabled=True,
    )
    sections = make_sections()

    result = await route_sections(
        sections=sections,
        abstract="abstract",
        budget_manager=budget,
    )

    assert not result.success
    assert len(result.not_found) == 9


# --- Budget exhaustion ---

@pytest.mark.asyncio
async def test_router_budget_exhausted():
    budget = BudgetManager(
        provider=MagicMock(),
        max_spend_usd=0.0,
        warn_at_usd=0.0,
        enabled=True,
    )
    sections = make_sections()

    result = await route_sections(
        sections=sections,
        abstract="abstract",
        budget_manager=budget,
    )

    assert not result.success
    assert len(result.not_found) == 9


# --- Provider error ---

@pytest.mark.asyncio
async def test_router_provider_error():
    provider = MagicMock()
    provider.model = "anthropic/claude-3-haiku"
    provider.complete = AsyncMock(side_effect=LLMProviderError("provider down"))

    budget = BudgetManager(
        provider=provider,
        max_spend_usd=5.0,
        warn_at_usd=3.0,
        enabled=True,
    )
    sections = make_sections()

    result = await route_sections(
        sections=sections,
        abstract="abstract",
        budget_manager=budget,
    )

    assert not result.success
    assert "provider down" in result.error


# ---------------------------------------------------------------------------
# Keyword boost tests
# ---------------------------------------------------------------------------

from quantforge.strategy.extraction.router import keyword_boost
from quantforge.llm.prompts.strategy.routing import build_routing_prompt


def _section(index: int, heading: str, content: str) -> Section:
    return Section(
        index=index,
        heading=heading,
        content=content,
        formula_quality=FormulaQuality.CLEAN,
    )


def test_keyword_boost_finds_exit_in_results_section():
    """A 'Results' section containing 'stop loss' gets boosted to exit."""
    sections = [_section(1, "Results", "We apply a stop loss at 2% below entry. " * 10)]
    routing_map: dict = {}
    not_found = ["exit"]

    boosted, still_not_found = keyword_boost(sections, routing_map, not_found)

    assert "exit" in boosted
    assert 1 in boosted["exit"]
    assert "exit" not in still_not_found


def test_keyword_boost_finds_entry_in_discussion_section():
    """A 'Discussion' section containing 'buy signal' gets boosted to entry_signal."""
    sections = [_section(3, "Discussion", "The buy signal fires when RSI crosses 30. " * 10)]
    routing_map: dict = {}
    not_found = ["entry_signal"]

    boosted, still_not_found = keyword_boost(sections, routing_map, not_found)

    assert "entry_signal" in boosted
    assert 3 in boosted["entry_signal"]
    assert "entry_signal" not in still_not_found


def test_keyword_boost_does_not_duplicate_already_mapped_pillars():
    """
    keyword_boost only operates on pillars in not_found.
    A pillar already in routing_map must not be touched.
    """
    sections = [
        _section(1, "Entry Rules", "buy signal fires at 9:40 AM. " * 10),
        _section(2, "More Entry", "another entry condition here. " * 10),
    ]
    # LLM already mapped entry_signal → section 1
    routing_map = {"entry_signal": [1]}
    not_found: list[str] = []  # entry_signal is NOT in not_found

    boosted, still_not_found = keyword_boost(sections, routing_map, not_found)

    # Must not add section 2 to entry_signal (it wasn't in not_found)
    assert boosted["entry_signal"] == [1]


def test_keyword_boost_returns_still_not_found_when_no_keywords_match():
    """A section with no trading vocabulary keeps its pillar in not_found."""
    sections = [
        _section(1, "Introduction", "This paper studies mathematical proofs. " * 10),
        _section(2, "Methods", "We use Fourier transforms and spectral analysis. " * 10),
    ]
    routing_map: dict = {}
    not_found = ["exit"]

    boosted, still_not_found = keyword_boost(sections, routing_map, not_found)

    assert "exit" not in boosted
    assert "exit" in still_not_found


def test_keyword_boost_multiple_pillars_from_one_section():
    """One section containing both 'stop loss' and 'position size' maps to both pillars."""
    content = "We set a stop loss at 1 ATR and size the position based on 1% risk per trade. " * 10
    sections = [_section(5, "Risk and Sizing", content)]
    routing_map: dict = {}
    not_found = ["exit", "risk_management", "position_sizing"]

    boosted, still_not_found = keyword_boost(sections, routing_map, not_found)

    # Both pillars match via keywords in the same section
    for pillar in ("exit", "risk_management", "position_sizing"):
        assert pillar in boosted, f"{pillar} should have been boosted"
        assert 5 in boosted[pillar], f"section 5 should be in {pillar}"


def test_keyword_boost_empty_sections_returns_all_not_found():
    """With no sections, all pillars stay in not_found."""
    routing_map: dict = {}
    not_found = ["exit", "entry_signal", "position_sizing"]

    boosted, still_not_found = keyword_boost([], routing_map, not_found)

    assert boosted == {}
    assert set(still_not_found) == {"exit", "entry_signal", "position_sizing"}


def test_keyword_boost_case_insensitive():
    """'STOP LOSS' in content must match the 'stop loss' keyword."""
    sections = [_section(2, "Risk", "THE TRADER MUST SET A STOP LOSS RULE HERE. " * 10)]
    routing_map: dict = {}
    not_found = ["exit"]

    boosted, still_not_found = keyword_boost(sections, routing_map, not_found)

    assert "exit" in boosted
    assert 2 in boosted["exit"]


# ---------------------------------------------------------------------------
# Snippet routing tests
# ---------------------------------------------------------------------------


def test_route_sections_sends_content_snippets_in_prompt():
    """
    build_routing_prompt must include content snippets after ' — ' for each section,
    not just section titles.
    """
    sections = [
        _section(1, "Entry Strategy", "We apply a momentum filter to select entries."),
        _section(2, "Exit Rules", "Positions are closed at a 2% trailing stop."),
    ]
    prompt = build_routing_prompt(
        abstract="A momentum strategy paper.",
        section_titles=sections,
    )

    # Each section line must have ' — ' separating title from snippet
    assert " — " in prompt
    # Snippet content must appear in the prompt
    assert "momentum filter" in prompt or "momentum" in prompt
    assert "trailing stop" in prompt or "stop" in prompt


@pytest.mark.asyncio
async def test_keyword_boost_runs_after_llm():
    """
    LLM returns exit in not_found, but section content has 'trailing stop' →
    keyword boost adds it to routing_map so exit is no longer not_found.
    """
    sections = [
        # heading is generic but content mentions trailing stop
        _section(3, "Conclusion", "We use a trailing stop of 1 ATR to manage exits. " * 10),
        _section(4, "Entry Rules", "Buy when momentum is positive. " * 10),
    ]

    # LLM only found entry_signal; exit is not_found
    llm_response_data = {
        "routing_map": {
            "entry_signal": [4],
            "market_regime": [],
            "market_eligibility": [],
            "asset_selection": [],
            "position_sizing": [],
            "risk_management": [],
            "exit": [],
            "portfolio": [],
            "backtesting": [],
        },
        "not_found": ["exit"],
    }

    provider = MagicMock()
    provider.model = "anthropic/claude-3-haiku"
    provider.complete = AsyncMock(return_value=LLMResponse(
        content=json.dumps(llm_response_data),
        model="anthropic/claude-3-haiku",
        input_tokens=200,
        output_tokens=100,
        total_tokens=300,
    ))
    budget = BudgetManager(
        provider=provider,
        max_spend_usd=5.0,
        warn_at_usd=3.0,
        enabled=True,
    )

    result = await route_sections(
        sections=sections,
        abstract="A simple momentum strategy.",
        budget_manager=budget,
        paper_id="boost-test",
    )

    assert result.success
    # Keyword boost must have rescued exit from not_found
    assert "exit" in result.routing_map, "exit should be in routing_map after keyword boost"
    assert 3 in result.routing_map["exit"]
    assert "exit" not in result.not_found


@pytest.mark.asyncio
async def test_keyword_boost_logged_when_boost_occurs(caplog):
    """When keyword boost adds a pillar, a log message is emitted."""
    import logging

    sections = [
        _section(7, "Analysis", "The stop loss is set at 2 ATR below entry. " * 10),
    ]
    llm_response_data = {
        "routing_map": {
            "entry_signal": [],
            "market_regime": [],
            "market_eligibility": [],
            "asset_selection": [],
            "position_sizing": [],
            "risk_management": [],
            "exit": [],
            "portfolio": [],
            "backtesting": [],
        },
        "not_found": ["exit"],
    }

    provider = MagicMock()
    provider.model = "anthropic/claude-3-haiku"
    provider.complete = AsyncMock(return_value=LLMResponse(
        content=json.dumps(llm_response_data),
        model="anthropic/claude-3-haiku",
        input_tokens=100,
        output_tokens=50,
        total_tokens=150,
    ))
    budget = BudgetManager(
        provider=provider,
        max_spend_usd=5.0,
        warn_at_usd=3.0,
        enabled=True,
    )

    with caplog.at_level(logging.INFO, logger="quantforge.strategy.extraction.router"):
        result = await route_sections(
            sections=sections,
            abstract="abstract",
            budget_manager=budget,
            paper_id="log-test",
        )

    assert result.success
    assert "exit" in result.routing_map

    # A log record mentioning the boosted pillar must have been emitted
    boost_logs = [r for r in caplog.records if "exit" in r.message and "boost" in r.message.lower()]
    assert boost_logs, (
        "Expected a log message mentioning 'exit' and 'boost'. "
        f"Got: {[r.message for r in caplog.records]}"
    )


def test_sections_stating_costs_reach_backtesting():
    from quantforge.strategy.extraction.router import boost_cost_sections

    sections = [
        Section(index=0, heading="Sell Rule", content="Taxes, commissions, and slippage are excluded."),
        Section(index=1, heading="Intro", content="A commission was formed."),
    ]
    boosted = boost_cost_sections(sections, {"backtesting": [1], "exit": [0]})
    assert boosted == {"backtesting": [0, 1], "exit": [0]}


def _empty(finish="length", out=1000) -> LLMResponse:
    return LLMResponse(content="", model="gpt-5.4-mini", input_tokens=3000, output_tokens=out,
                       total_tokens=3000 + out, finish_reason=finish)


@pytest.mark.asyncio
async def test_an_empty_answer_is_retried_with_more_room_and_then_succeeds():  # done by the budget manager
    """A thinking model can spend its whole token limit thinking and send nothing."""
    provider = MagicMock()
    provider.model = "gpt-5.4-mini"
    provider.complete = AsyncMock(side_effect=[_empty(), make_llm_response(VALID_ROUTING_RESPONSE)])
    budget = BudgetManager(provider=provider, max_spend_usd=5.0, warn_at_usd=3.0, enabled=True)
    result = await route_sections(make_sections(), "An abstract.", budget, max_tokens=1000)
    assert result.success is True
    limits = [call.args[0].max_tokens for call in provider.complete.call_args_list]
    assert limits == [1000, 4000]


@pytest.mark.asyncio
async def test_two_empty_answers_fail_with_a_message_that_says_why():
    provider = MagicMock()
    provider.model = "gpt-5.4-mini"
    provider.complete = AsyncMock(side_effect=[_empty(), _empty(out=4000)])
    budget = BudgetManager(provider=provider, max_spend_usd=5.0, warn_at_usd=3.0, enabled=True)
    result = await route_sections(make_sections(), "", budget, max_tokens=1000)
    assert result.success is False
    assert "empty answer" in result.error and "finish_reason=length" in result.error and "retry" in result.error


@pytest.mark.asyncio
async def test_any_call_that_gets_an_empty_answer_is_retried_with_more_room_and_both_are_billed():
    """Not only routing: the extraction groups and the validation go through the same budget manager."""
    from quantforge.llm.provider import LLMRequest

    provider = MagicMock()
    provider.model = "gpt-5.4-mini"
    provider.complete = AsyncMock(side_effect=[_empty(), make_llm_response({"ok": True})])
    budget = BudgetManager(provider=provider, max_spend_usd=5.0, warn_at_usd=3.0, enabled=True)
    response = await budget.call(LLMRequest(prompt="p", max_tokens=6000), task="strategy_extraction", paper_id="x")
    assert json.loads(response.content) == {"ok": True}
    assert [c.args[0].max_tokens for c in provider.complete.call_args_list] == [6000, 16000]
    assert len(budget.call_log()) == 2                      # the empty call cost money too

    provider.complete = AsyncMock(return_value=_empty(out=16000))
    budget = BudgetManager(provider=provider, max_spend_usd=5.0, warn_at_usd=3.0, enabled=True)
    await budget.call(LLMRequest(prompt="p", max_tokens=16000), task="strategy_extraction", paper_id="y")
    assert provider.complete.call_count == 1                # already at the cap: no endless retrying
