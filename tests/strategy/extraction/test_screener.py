# tests/strategy/extraction/test_screener.py

import json
import pytest
from unittest.mock import AsyncMock, MagicMock

from quantforge.llm.budget import BudgetManager
from quantforge.llm.provider import LLMResponse, LLMProviderError
from quantforge.strategy.extraction.screener import (
    screen_paper,
    ScreeningResult,
)

PROCEED_RESPONSE = {
    "proceed": True,
    "reason": "Paper describes a mechanical momentum strategy with explicit entry rules.",
    "signals_found": [
        "Explicit entry signal based on 12-1 month momentum",
        "Specific asset class: US equities",
        "Defined data inputs: monthly closing prices",
    ],
}

SKIP_RESPONSE = {
    "proceed": False,
    "reason": "Paper reports regression findings without implementable trading rules.",
    "signals_found": [],
}

SAMPLE_ABSTRACT = """
We study cross-sectional momentum strategies in US equity markets.
Using monthly CRSP data from 1963 to 2020, we construct a strategy
that buys the top decile of stocks ranked by 12-1 month return and
sells the bottom decile. The strategy rebalances monthly at month-end close.
Entry is at the first trading day of the following month.
"""

RESEARCH_ONLY_ABSTRACT = """
We examine the relationship between market liquidity and asset pricing
using a panel regression framework. Our findings suggest that illiquidity
is priced in the cross-section of returns with a coefficient of 0.23.
We contribute to the asset pricing literature by documenting this effect
across 42 countries.
"""


def make_llm_response(data: dict) -> LLMResponse:
    return LLMResponse(
        content=json.dumps(data),
        model="gpt-4o-mini",
        input_tokens=250,
        output_tokens=80,
        total_tokens=330,
    )


def make_budget(response: LLMResponse) -> BudgetManager:
    provider = MagicMock()
    provider.model = "gpt-4o-mini"
    provider.complete = AsyncMock(return_value=response)
    return BudgetManager(
        provider=provider,
        max_spend_usd=5.0,
        warn_at_usd=3.0,
        enabled=True,
        max_calls_per_paper=20,
    )


# --- Proceed cases ---

@pytest.mark.asyncio
async def test_screen_returns_proceed_true():
    budget = make_budget(make_llm_response(PROCEED_RESPONSE))
    result = await screen_paper(
        title="Cross-Sectional Momentum",
        abstract=SAMPLE_ABSTRACT,
        budget_manager=budget,
    )
    assert result.proceed is True
    assert result.success is True
    assert len(result.signals_found) == 3


@pytest.mark.asyncio
async def test_screen_records_token_counts():
    budget = make_budget(make_llm_response(PROCEED_RESPONSE))
    result = await screen_paper(
        title="Momentum Study",
        abstract=SAMPLE_ABSTRACT,
        budget_manager=budget,
    )
    assert result.input_tokens == 250
    assert result.output_tokens == 80


@pytest.mark.asyncio
async def test_screen_proceed_has_reason():
    budget = make_budget(make_llm_response(PROCEED_RESPONSE))
    result = await screen_paper(
        title="Momentum Study",
        abstract=SAMPLE_ABSTRACT,
        budget_manager=budget,
    )
    assert result.reason != ""
    assert len(result.reason) > 10


# --- Skip cases ---

@pytest.mark.asyncio
async def test_screen_returns_proceed_false_for_research_only():
    budget = make_budget(make_llm_response(SKIP_RESPONSE))
    result = await screen_paper(
        title="Liquidity and Asset Pricing",
        abstract=RESEARCH_ONLY_ABSTRACT,
        budget_manager=budget,
    )
    assert result.proceed is False
    assert result.success is True
    assert result.signals_found == []


@pytest.mark.asyncio
async def test_screen_no_abstract_defaults_to_proceed():
    """Papers with no abstract are allowed through — better than silent skip."""
    budget = make_budget(make_llm_response(PROCEED_RESPONSE))
    result = await screen_paper(
        title="Momentum Study",
        abstract="",
        budget_manager=budget,
    )
    assert result.proceed is True
    # LLM was never called — no abstract to screen
    budget._provider.complete.assert_not_called()


@pytest.mark.asyncio
async def test_screen_no_abstract_whitespace_defaults_to_proceed():
    budget = make_budget(make_llm_response(PROCEED_RESPONSE))
    result = await screen_paper(
        title="Momentum Study",
        abstract="   \n  ",
        budget_manager=budget,
    )
    assert result.proceed is True
    budget._provider.complete.assert_not_called()


# --- Error handling: fail open, a failed screen is not a reason to skip ---

@pytest.mark.asyncio
async def test_screen_malformed_json_defaults_to_proceed():
    provider = MagicMock()
    provider.model = "gpt-4o-mini"
    provider.complete = AsyncMock(return_value=LLMResponse(
        content="not json at all {{",
        model="gpt-4o-mini",
        input_tokens=200,
        output_tokens=10,
        total_tokens=210,
    ))
    budget = BudgetManager(
        provider=provider,
        max_spend_usd=5.0,
        warn_at_usd=3.0,
        enabled=True,
    )
    result = await screen_paper(
        title="Test Paper",
        abstract=SAMPLE_ABSTRACT,
        budget_manager=budget,
    )
    assert result.proceed is True
    assert "unparseable after retry" in result.reason
    assert provider.complete.await_count == 2


@pytest.mark.asyncio
async def test_screen_provider_error_defaults_to_proceed():
    provider = MagicMock()
    provider.model = "gpt-4o-mini"
    provider.complete = AsyncMock(
        side_effect=LLMProviderError("provider down")
    )
    budget = BudgetManager(
        provider=provider,
        max_spend_usd=5.0,
        warn_at_usd=3.0,
        enabled=True,
    )
    result = await screen_paper(
        title="Test Paper",
        abstract=SAMPLE_ABSTRACT,
        budget_manager=budget,
    )
    assert result.proceed is True
    assert "provider error" in result.reason


@pytest.mark.asyncio
async def test_screen_budget_exhausted_defaults_to_proceed():
    provider = MagicMock()
    provider.complete = AsyncMock()
    budget = BudgetManager(
        provider=provider,
        max_spend_usd=0.0,
        warn_at_usd=0.0,
        enabled=True,
    )
    result = await screen_paper(
        title="Test Paper",
        abstract=SAMPLE_ABSTRACT,
        budget_manager=budget,
    )
    assert result.proceed is True
    provider.complete.assert_not_called()


# --- ScreeningResult helpers ---

def test_skip_classmethod():
    result = ScreeningResult.skip(reason="Not a strategy paper.")
    assert result.proceed is False
    assert result.success is True
    assert result.reason == "Not a strategy paper."


def test_skip_classmethod_with_error():
    result = ScreeningResult.skip(reason="Failed.", error="timeout")
    assert result.proceed is False
    assert result.success is False
    assert result.error == "timeout"


def test_proceed_classmethod():
    result = ScreeningResult.proceed_result(
        reason="Has entry rules.",
        signals=["momentum signal", "equity universe"],
    )
    assert result.proceed is True
    assert len(result.signals_found) == 2