
# src/quantforge/strategy/extraction/router.py

"""
Call 1 — Section Router.

Sends section titles and the abstract to the LLM.
Returns a mapping of pillar names to relevant section indices,
plus a list of pillars for which no relevant section was found.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field

from quantforge.llm.budget import BudgetManager
from quantforge.llm.provider import LLMRequest, LLMProviderError
from quantforge.llm.prompts.strategy.routing import (
    SYSTEM_PROMPT,
    MODIFICATIONS_KEY,
    PILLARS,
    build_routing_prompt,
)
from quantforge.strategy.extraction.chunker import Section

logger = logging.getLogger(__name__)

# At the top of router.py add:

PILLAR_KEYWORDS: dict[str, list[str]] = {
    "entry_signal": [
        "buy", "long", "enter", "entry signal", "go long",
        "purchase", "open position", "signal fires", "trigger",
        "buy signal", "entry rule", "enter when", "entry condition",
    ],
    "exit": [
        "sell", "exit", "stop loss", "stop-loss", "take profit",
        "close position", "exit rule", "sell signal", "exit when",
        "profit target", "trailing stop", "exit condition",
    ],
    "position_sizing": [
        "position size", "kelly criterion", "risk per trade",
        "allocation", "bet size", "stake", "weight", "fraction",
        "size the position", "how much to buy",
    ],
    "risk_management": [
        "stop loss", "drawdown", "risk limit", "maximum loss",
        "volatility targeting", "risk budget", "exposure limit",
        "risk per", "daily loss limit",
    ],
    "market_regime": [
        "bull market", "bear market", "regime", "trend filter",
        "market condition", "moving average filter", "market state",
        "uptrend", "downtrend", "risk-on", "risk-off",
    ],
    "market_eligibility": [
        "market breadth", "advance decline", "only trade when",
        "filter the market", "market gate", "eligibility",
        "not trade when", "market filter",
    ],
    "asset_selection": [
        "universe", "stock selection", "asset selection",
        "eligible stocks", "filter stocks", "rank stocks",
        "screen", "selection criteria", "eligible securities",
    ],
    "portfolio": [
        "portfolio", "allocation", "rebalance", "diversification",
        "number of positions", "portfolio construction",
        "long short", "net exposure", "gross exposure",
    ],
    "backtesting": [
        "backtest", "in-sample", "out-of-sample", "sharpe ratio",
        "cagr", "maximum drawdown", "transaction costs",
        "historical simulation", "walk forward",
    ],
}

_COST_TERMS = (
    r"commissions?", r"slippage", r"transaction costs?", r"management fees?",
)


def boost_cost_sections(
    sections: list[Section],
    routing_map: dict[str, list[int]],
) -> dict[str, list[int]]:
    """
    Send every section that discusses trading costs to backtesting.

    Cost assumptions often sit beside the trading rules, where the router
    files them under entry or exit only. A section naming two different cost
    terms is treated as stating them. Returns a new map.
    """
    costly = [
        s.index for s in sections
        if sum(bool(re.search(rf"\b{t}\b", s.content, re.I)) for t in _COST_TERMS) >= 2
    ]
    current = list(routing_map.get("backtesting", []))
    added = [i for i in costly if i not in current]
    if not added:
        return routing_map
    logger.info("Cost boost: sections %s added to backtesting", added)
    return {**routing_map, "backtesting": sorted(current + added)}


def keyword_boost(
    sections: list[Section],
    routing_map: dict[str, list[int]],
    not_found: list[str],
) -> tuple[dict[str, list[int]], list[str]]:
    """
    Scan section content for trading keywords and inject into routing map.
    Runs before the LLM call — free, deterministic.

    For each pillar still in not_found or with no sections mapped,
    scan all section content for that pillar's keywords.
    If found, add those sections to the routing map.
    """
    boosted_map = {k: list(v) for k, v in routing_map.items()}
    still_not_found = []

    for pillar in not_found:
        keywords = PILLAR_KEYWORDS.get(pillar, [])
        if not keywords:
            still_not_found.append(pillar)
            continue

        matched_indices = []
        for section in sections:
            content_lower = section.content.lower()
            if any(kw.lower() in content_lower for kw in keywords):
                matched_indices.append(section.index)

        if matched_indices:
            boosted_map[pillar] = matched_indices
            logger.info(
                "Keyword boost: pillar %r found in sections %s via keyword scan",
                pillar, matched_indices,
            )
        else:
            still_not_found.append(pillar)

    return boosted_map, still_not_found

@dataclass
class RoutingResult:
    """Output of the section router call."""
    routing_map: dict[str, list[int]] = field(default_factory=dict)
    not_found: list[str] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    success: bool = True
    error: str | None = None


def _parse_routing_response(content: str) -> dict:
    """
    Parse JSON from the routing call response.
    Strips markdown fences if present.
    """
    text = content.strip()
    if text.startswith("```"):
        lines = text.split("\n")
        text = "\n".join(
            line for line in lines
            if not line.startswith("```")
        ).strip()
    return json.loads(text, strict=False)


async def route_sections(
    sections: list[Section],
    abstract: str,
    budget_manager: BudgetManager,
    max_tokens: int = 1000,
    paper_id: str | None = None,
) -> RoutingResult:
    """
    Call 1 — route paper sections to strategy pillars.
    After LLM routing, applies keyword boost for any pillar still not found.
    """
    result = RoutingResult()

    if not sections:
        logger.warning("Router received no sections — all pillars go to not_found")
        result.not_found = list(PILLARS)
        result.success = False
        result.error = "No sections available for routing"
        return result

    prompt = build_routing_prompt(
        abstract=abstract,
        section_titles=sections,
    )

    request = LLMRequest(
        system_prompt=SYSTEM_PROMPT,
        prompt=prompt,
        max_tokens=max_tokens,
        temperature=0.0,
    )

    for attempt in range(1, 3):
        try:
            response = await budget_manager.call(
                request=request,
                task="strategy_routing",
                paper_id=paper_id,
            )
            result.input_tokens = response.input_tokens
            result.output_tokens = response.output_tokens

            if not (response.content or "").strip():
                # The budget manager already retried an empty answer with more room; say plainly what happened.
                result.success = False
                result.error = (f"The model sent an empty answer (finish_reason={response.finish_reason}, "
                                f"{response.output_tokens} output tokens), even after a retry with more room.")
                result.not_found = list(PILLARS)
                return result

            parsed = _parse_routing_response(response.content)
            routing_map = parsed.get("routing_map", {})
            not_found = parsed.get("not_found", [])

            # Ensure all pillars are accounted for
            for pillar in PILLARS:
                if pillar not in routing_map and pillar not in not_found:
                    not_found.append(pillar)

            # Filter out indices that don't exist in our section list
            valid_indices = {s.index for s in sections}
            cleaned_map: dict[str, list[int]] = {}
            for pillar, indices in routing_map.items():
                valid = [i for i in indices if i in valid_indices]
                if valid:
                    cleaned_map[pillar] = valid
                elif pillar != MODIFICATIONS_KEY:
                    not_found.append(pillar)

            # "modifications" is not a pillar — it is never "not found"
            not_found = [p for p in not_found if p != MODIFICATIONS_KEY]

            # --- Keyword boost AFTER LLM ---
            # Catches pillars with rules buried in prose under non-obvious headings
            boosted_map, still_not_found = keyword_boost(
                sections=sections,
                routing_map=cleaned_map,
                not_found=list(set(not_found)),
            )
            boosted_map = boost_cost_sections(sections, boosted_map)
            result.routing_map = boosted_map
            # The model sometimes routes a pillar AND lists it as not found;
            # a pillar with sections must be extracted.
            result.not_found = [p for p in still_not_found if not boosted_map.get(p)]
            result.success = True

            logger.info(
                "Router: %d pillars mapped (%d via LLM, %d via keyword boost), "
                "%d not found",
                len(boosted_map),
                len(cleaned_map),
                len(boosted_map) - len(cleaned_map),
                len(still_not_found),
            )
            return result

        except json.JSONDecodeError as e:
            if attempt == 1:
                logger.warning(
                    "Router: malformed JSON on attempt %d — retrying: %s",
                    attempt, e,
                )
                continue
            logger.error("Router: malformed JSON after retry — marking failed")
            result.success = False
            result.error = f"Malformed JSON after retry: {e}"
            result.not_found = list(PILLARS)
            return result

        except LLMProviderError as e:
            logger.error("Router: LLM provider error: %s", e)
            result.success = False
            result.error = str(e)
            result.not_found = list(PILLARS)
            return result

        except Exception as e:
            logger.error("Router: unexpected error: %s", e)
            result.success = False
            result.error = str(e)
            result.not_found = list(PILLARS)
            return result

    return result