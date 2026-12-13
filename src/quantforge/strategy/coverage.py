"""A plain account of what an extraction found in a paper and what it did not.

Pure and deterministic (no LLM, no database): it reads a StrategySpecification and says, for each of the nine
strategy parts, whether the paper gave it, where, what is missing, and what that means for a backtest. The words
about what each part is are fixed here; every statement about the paper comes from the spec itself.
"""

from __future__ import annotations

from quantforge.strategy.models.spec import PILLAR_NAMES, StrategySpecification

LABELS = {
    "market_regime": "Market regime",
    "market_eligibility": "Market eligibility",
    "asset_selection": "Asset selection",
    "entry_signal": "Entry signal",
    "position_sizing": "Position sizing",
    "risk_management": "Risk management",
    "exit": "Exit",
    "portfolio": "Portfolio",
    "backtesting": "Backtest setup",
}

MEANING = {
    "market_regime": "When the strategy is switched on or off because of the market's condition.",
    "market_eligibility": "Which markets or instruments the strategy may trade at all.",
    "asset_selection": "How it picks or ranks the instruments to hold from those eligible.",
    "entry_signal": "The rule that says when to buy or sell short.",
    "position_sizing": "How much to put into each position.",
    "risk_management": "Stops, loss limits and other protection beyond the exit rule.",
    "exit": "The rule that says when to close a position.",
    "portfolio": "How positions are combined: limits, rebalancing, cash.",
    "backtesting": "The test the paper ran: period, data, costs, benchmark.",
}

# What it means for a backtest when the paper gives nothing for the part. Fixed wording, not a judgement of the paper.
IF_MISSING = {
    "market_regime": "The backtest will trade in every market condition unless you add a regime rule.",
    "market_eligibility": "The paper does not limit the markets; you choose the universe to test on.",
    "asset_selection": "The paper does not say how to choose instruments; you choose the list or the ranking.",
    "entry_signal": "There is no entry rule to run. A backtest needs one before it can trade.",
    "position_sizing": "The paper does not say how much to hold; the backtest needs a sizing choice from you.",
    "risk_management": "The paper has no stop or loss limit; the backtest runs without one unless you add it.",
    "exit": "There is no exit rule to run. A backtest needs one to close positions.",
    "portfolio": "The paper does not say how positions combine; the backtest needs a portfolio choice from you.",
    "backtesting": "The paper's own test setup is not stated, so its results cannot be compared with yours directly.",
}

FOUND, PARTIAL, NOT_FOUND = "found", "partial", "not_found"
_FROM_COVERAGE = {"present": FOUND, "partial": PARTIAL, "absent": NOT_FOUND}


def state_of(spec: StrategySpecification, name: str) -> str:
    pillar = getattr(spec.pillars, name)
    value = getattr(getattr(spec.component_coverage, name), "value", None)
    if value in _FROM_COVERAGE:
        return _FROM_COVERAGE[value]
    return FOUND if pillar.present is True else PARTIAL if pillar.present == "partial" else NOT_FOUND


def coverage_report(spec: StrategySpecification, choices: dict | None = None, options: dict | None = None) -> dict:
    """One row per pillar, plus a summary the screen can show first.

    `choices` (what the person decided per part) and `options` (variants that already add a rule for a part) come from
    strategy/gaps.py; without them every gap is simply open.
    """
    choices, options = choices or {}, options or {}
    missing = {m.pillar: m for m in spec.missing_components}
    rows = []
    for name in PILLAR_NAMES:
        pillar = getattr(spec.pillars, name)
        state = state_of(spec, name)
        gap = missing.get(name)
        provenance = {"explicit": 0, "inferred": 0, "quantforge_added": 0}
        for rule in pillar.rules:
            provenance[rule.provenance.value] = provenance.get(rule.provenance.value, 0) + 1
        rows.append({
            "pillar": name,
            "label": LABELS[name],
            "meaning": MEANING[name],
            "state": state,
            "component_status": pillar.component_status,
            "rules": len(pillar.rules),
            "rules_by_source": provenance,
            "where_found": pillar.source_note,
            "what_is_missing": pillar.missing_note or (gap.description if gap else None),
            "impact": gap.impact.value if gap else None,
            "action": gap.recommended_action.value if gap else None,
            "implication": gap.implication if gap else None,
            "for_a_backtest": None if state == FOUND else IF_MISSING[name],
            "blocks_backtest": bool(gap and gap.recommended_action.value == "blocks_implementation"),
            "needs_your_decision": bool(gap and gap.recommended_action.value == "requires_human_decision"),
            "choice": choices.get(name),
            "variants": options.get(name, []),
            "can_fill": state != FOUND,
        })
    count = lambda s: sum(1 for r in rows if r["state"] == s)  # noqa: E731
    blockers = [r["pillar"] for r in rows if r["blocks_backtest"] and r["choice"] is None]
    decisions = [r["pillar"] for r in rows if r["needs_your_decision"] and r["choice"] is None]
    open_gaps = [r["pillar"] for r in rows if r["can_fill"] and r["choice"] is None]
    found, partial, absent = count(FOUND), count(PARTIAL), count(NOT_FOUND)
    headline = f"The paper gives {found} of 9 parts in full"
    if partial:
        headline += f", {partial} in part"
    headline += f" and nothing for {absent}." if absent else "."
    return {
        "completeness_class": spec.completeness_class.value,
        "headline": headline,
        "found": found, "partial": partial, "not_found": absent,
        "blocks_backtest": blockers,
        "needs_your_decision": decisions,
        "open": open_gaps,
        "decided": [r["pillar"] for r in rows if r["choice"] is not None],
        "parts": rows,
    }
