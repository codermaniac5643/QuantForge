# src/quantforge/backtesting/variants.py
"""
Variant contracts: an approved base contract plus a rule QuantForge adds.
The base contract and the spec are never changed.
"""

from __future__ import annotations

from quantforge.backtesting.contract import StrategyContract

DEFAULT_RISK_VARIANT = "default_risk"


def default_risk_variant(
    base: StrategyContract, risk_pct: float, touch_pct: float | None = None,
) -> StrategyContract:
    """
    The base contract with a safety stop-loss from the buy price that limits the
    loss to `risk_pct` of total capital on a close, and with `touch_pct` an
    emergency level that sells on touch. Open questions it raises stay open for
    the user. Whether the paper already has risk management is for the checker.
    """
    if base.variant != "base":
        raise ValueError("a variant is made from a base contract")
    if base.bar != "1min" and (base.long is None or base.short is not None):
        raise ValueError("the default risk stop is built for long-only contracts so far")
    data = base.model_dump(mode="json", exclude_none=True)
    data |= {
        "contract_id": f"{base.contract_id}_{DEFAULT_RISK_VARIANT}",
        "contract_version": 1,
        "title": f"{base.title} + {risk_pct:g}% default risk",
        "variant": DEFAULT_RISK_VARIANT,
    }
    for side in ("long", "short"):
        if getattr(base, side) is None:
            continue
        stop = {"kind": "capital_at_risk", "side": side, "risk": {"percent": risk_pct},
                "sources": ["quantforge_added"]}
        if touch_pct is not None:
            stop["touch_risk"] = {"percent": touch_pct}
        data.setdefault("stops", []).append(stop)
    return StrategyContract.model_validate(data)
