# src/quantforge/strategy/defaults.py

"""
QuantForge default rules for pillars a paper does not provide.

A default is NOT something the paper says, so it can never go into a base spec
(evidence-first, and base specs forbid 'quantforge_added'). It is offered as a
variant's added rule, and only when the base spec's pillar is absent.

Currently: default risk per trade (risk_management).
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from quantforge.strategy.models.enums import ProvenanceLabel
from quantforge.strategy.models.spec import RuleObject, StrategySpecification

DEFAULT_RISK_VARIANT_NAME = "default_risk"


def load_default_risk_pct(config_path: Path) -> float:
    """Risk per trade, in percent of total capital, from strategy.json."""
    return _load_pct(config_path, "risk_per_trade_pct")


def load_default_touch_risk_pct(config_path: Path) -> float:
    """The lower emergency level that sells on touch, from strategy.json."""
    return _load_pct(config_path, "risk_per_trade_touch_pct")


def _load_pct(config_path: Path, key: str) -> float:
    data = json.loads(config_path.read_text(encoding="utf-8"))
    value = data.get("defaults", {}).get(key)
    if not isinstance(value, (int, float)) or not 0 < value <= 100:
        raise ValueError(f"{config_path}: defaults.{key} must be a number in (0, 100].")
    return float(value)


_TRAILING = re.compile(r"trailing|never .{0,40}down", re.I)
_ENTRY_STOP = re.compile(
    r"(?:below|above|from)\s+(?:the\s+)?(?:entry|buy|purchase)"
    r"|(?:hard|initial|fixed)\s+stop"
    r"|stop[- ]?loss[^.]{0,60}?\d+(?:\.\d+)?\s*(?:%|ATR|points|ticks)"
    r"|\d+(?:\.\d+)?\s*(?:%|ATR)\s+stop",
    re.I,
)


def is_entry_stop(text: str) -> bool:
    """
    True for a stop-loss measured from the buy point (the paper's own protection
    of capital). A trailing stop is a different thing: it follows the price and
    is an exit rule.
    """
    return bool(
        "stop" in text.lower() and not _TRAILING.search(text) and _ENTRY_STOP.search(text)
    )


def risk_management_absent(spec: StrategySpecification) -> bool:
    """
    True when the paper brings no risk management of its own: no risk_management
    rules, and no stop-loss from the buy point recorded in any other pillar.
    A trailing stop alone does not count.
    """
    if spec.pillars.risk_management.rules:
        return False
    return not any(
        is_entry_stop(f"{rule.description} {rule.notes or ''}")
        for pillar in (spec.pillars.exit, spec.pillars.position_sizing, spec.pillars.entry_signal)
        for rule in pillar.rules
    )


def default_risk_rule(spec: StrategySpecification, risk_pct: float) -> RuleObject | None:
    """
    The default per-trade risk rule, or None when the paper already provides
    risk management rules.

    A safety stop-loss from the buy point: the loss measured from the entry
    price may cost at most a fixed share of TOTAL capital, whatever the position
    size. With a 25% position and a 2% budget the stop sits 8% below the buy
    price. A trailing stop is separate and takes over as price moves up.
    """
    if not risk_management_absent(spec):
        return None
    frac = risk_pct / 100
    return RuleObject(
        rule_id="default_risk_1",
        description=(
            f"Safety stop-loss from the buy point: risk at most {risk_pct:g}% of total "
            "capital on each trade, whatever the position size. A trailing stop is "
            "separate and applies as price moves above the buy point; the stop in force "
            "is the higher of the two, and the safety stop never moves down."
        ),
        provenance=ProvenanceLabel.QUANTFORGE_ADDED,
        source_ref="QuantForge default: config/strategy.json defaults.risk_per_trade_pct",
        formula=(
            f"stop_price = entry_price * (1 - ({frac:g} * total_capital) / position_value); "
            "effective_stop = max(stop_price, trailing_stop)"
        ),
        notes=(
            f"Example: a position worth 25% of capital with a {risk_pct:g}% risk budget "
            f"puts the stop {risk_pct / 25 * 100:g}% below the buy price "
            f"({risk_pct:g}% of capital / 25% of capital). Written for long positions "
            "(mirror for shorts). If the position is no larger than the risk budget, no "
            "stop is needed to respect it. Safety default only: added because the paper "
            "specifies no risk management, and removed if the paper has any."
        ),
    )
