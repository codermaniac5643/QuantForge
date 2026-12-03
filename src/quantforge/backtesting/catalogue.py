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


@dataclass(frozen=True)
class SizingMethod:
    params: tuple[str, ...]
    needs_volatility: bool = False
    implemented: bool = True


SIZING: dict[str, SizingMethod] = {
    "fixed_weight": SizingMethod(("weight",)),
    # weight = (target / N) / volatility
    "inverse_volatility": SizingMethod(("target",), needs_volatility=True),
}
