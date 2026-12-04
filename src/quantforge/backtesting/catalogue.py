# src/quantforge/backtesting/catalogue.py
"""
The capability catalogue: every indicator and sizing method a contract may name.

A strategy is built from these parts, so a new paper normally needs only a new
contract. A kind not listed here is never substituted: the contract is reported
as REQUIRES_IMPLEMENTATION. The compute functions are in capabilities.py.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class Capability:
    inputs: int
    params: tuple[str, ...]
    # bars needed before the first valid value, from the inputs' own need
    warmup: Callable[[int, dict[str, float]], int]
    implemented: bool = True


def _window(need: int, p: dict[str, float]) -> int:
    return need + int(p["period"]) - 1


def _same(need: int, p: dict[str, float]) -> int:
    return need


INDICATORS: dict[str, Capability] = {
    "sma": Capability(1, ("period",), _window),
    "ema": Capability(1, ("period",), _window),
    "highest": Capability(1, ("period",), _window),
    "lowest": Capability(1, ("period",), _window),
    "stdev": Capability(1, ("period",), _window),
    "pct_change": Capability(1, (), lambda need, p: need + 1),
    "mean_abs_change": Capability(1, ("period",), lambda need, p: need + int(p["period"])),
    "band_above": Capability(2, ("factor", "multiple"), _same),  # centre + factor*multiple*width
    "band_below": Capability(2, ("factor", "multiple"), _same),
    "min_of": Capability(2, (), _same),
    "max_of": Capability(2, (), _same),
}


# For 1min contracts: values at each decision time of a session (intraday.py).
# Warmup counts whole earlier sessions needed.
INTRADAY_INDICATORS: dict[str, Capability] = {
    "session_open": Capability(1, (), lambda need, p: need),
    "previous_session_close": Capability(1, (), lambda need, p: need + 1),
    "time_of_day_abs_move": Capability(2, ("period",), lambda need, p: need + int(p["period"])),
    "gap_band_upper": Capability(3, ("multiplier",), _same),  # max(open, prev close) x (1 + m x move)
    "gap_band_lower": Capability(3, ("multiplier",), _same),  # min(open, prev close) x (1 - m x move)
    "session_vwap": Capability(1, (), lambda need, p: need),
    "daily_return_stdev": Capability(1, ("period",), lambda need, p: need + int(p["period"])),
    "min_of": Capability(2, (), _same),
    "max_of": Capability(2, (), _same),
}


@dataclass(frozen=True)
class SizingMethod:
    params: tuple[str, ...]
    needs_volatility: bool = False
    implemented: bool = True


SIZING: dict[str, SizingMethod] = {
    "fixed_weight": SizingMethod(("weight",)),
    # weight = (target / N) / volatility
    "inverse_volatility": SizingMethod(("target",), needs_volatility=True),
    # 1min: units = floor(equity x min(cap, target / volatility) / day's open)
    "volatility_target": SizingMethod(("target", "cap"), needs_volatility=True),
}
