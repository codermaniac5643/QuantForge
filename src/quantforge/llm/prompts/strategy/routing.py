# src/quantforge/llm/prompts/strategy/routing.py

"""
Call 1 — Section Router prompt.

Input:  section titles + abstract
Output: mapping of pillar names to relevant section indices + not_found list
"""

from __future__ import annotations

import re

_PAGE_MARKER = re.compile(r"^\[page \d+\]\s*")

SYSTEM_PROMPT = """You are a systematic trading research analyst.
Your task is to map strategy pillars to the most relevant sections of a research paper.

You must respond with a valid JSON object only. No preamble, no explanation, no markdown fences.
"""

PILLARS = [
    "market_regime",
    "market_eligibility",
    "asset_selection",
    "entry_signal",
    "position_sizing",
    "risk_management",
    "exit",
    "portfolio",
    "backtesting",
]

# Not a pillar: sections where the paper proposes and tests changes to its own
# base strategy (extracted separately into the spec's `modifications` block).
MODIFICATIONS_KEY = "modifications"
MODIFICATIONS_DESCRIPTION = (
    "Changes the paper itself proposes to its base strategy (alternative rules, "
    "new signals, parameter optimisation, enhancements) together with the sections "
    "that report or discuss how those changes performed (including walk-forward or "
    "re-validation procedures the paper adds, optional overlays or hedges added on top "
    "of the base strategy, alternative implementations such as replicating the strategy "
    "with different instruments, and the Results and Discussion sections). "
    "Comparisons with other strategies or factors, regression analyses and decompositions "
    "are analysis, NOT modifications. "
    "Do NOT also route these sections to any pillar unless they "
    "restate the base strategy. Leave empty if the paper only describes one strategy."
)

PILLAR_DESCRIPTIONS = {
    "market_regime": "Market condition classification (bull/bear, volatility, breadth, moving averages)",
    "market_eligibility": "Market-level gates that allow or block ALL new entries (regime gates, total exposure limits) — NOT individual trade filters",
    "asset_selection": "What instruments to trade and how to select/filter/rank them",
    "entry_signal": "Exact conditions and formulas that trigger a trade entry, including per-trade filters (min R:R, timing restrictions)",
    "position_sizing": "How large each position is and how it is managed after entry",
    "risk_management": "Stop-losses, drawdown limits, risk-per-trade rules",
    "exit": "When and how to exit positions (rebalancing, stops, profit targets)",
    "portfolio": "Portfolio construction, allocation, rebalancing across positions",
    "backtesting": "Test methodology, data period, performance metrics reported",
}


def build_routing_prompt(
    abstract: str,
    section_titles: list[tuple[int, str]],  # [(index, heading), ...]
) -> str:
    """
    Build the routing prompt.

    Args:
        abstract: Paper abstract text.
        section_titles: List of (section_index, heading) tuples.

    Returns:
        User prompt string.
    """
    pillar_list = "\n".join(
        f"  - {name}: {desc}"
        for name, desc in {
            **PILLAR_DESCRIPTIONS,
            MODIFICATIONS_KEY: MODIFICATIONS_DESCRIPTION,
        }.items()
    )

    # Change section_list from titles only to titles + snippet
    section_list = "\n".join(
        f"  [{i}] {title} — {_PAGE_MARKER.sub('', content, count=1)[:80].strip().replace(chr(10), ' ')}..."
        for i, title, content in [
            (s.index, s.heading, s.content) for s in section_titles
        ]
    )

    return f"""You are routing a research paper's sections to strategy extraction pillars.

ABSTRACT:
{(abstract or '')[:1500]}

SECTIONS (index: title):
{section_list}

PILLARS TO MAP:
{pillar_list}

TASK:
For each pillar, list the section indices most likely to contain relevant content.
A section can appear under multiple pillars.
If no section seems relevant for a pillar, include it in "not_found".
Use the section index shown in square brackets. Section headings may carry the paper's own numbering (e.g. "4.2"); do not confuse that with the index.

REQUIRED OUTPUT FORMAT (JSON only, no other text):
{{
  "routing_map": {{
    "market_regime": [<indices>],
    "market_eligibility": [<indices>],
    "asset_selection": [<indices>],
    "entry_signal": [<indices>],
    "position_sizing": [<indices>],
    "risk_management": [<indices>],
    "exit": [<indices>],
    "portfolio": [<indices>],
    "backtesting": [<indices>],
    "modifications": [<indices>]
  }},
  "not_found": ["pillar_name", ...]
}}"""