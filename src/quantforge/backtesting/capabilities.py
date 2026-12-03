# src/quantforge/backtesting/capabilities.py
"""
Compute functions behind the capability catalogue (Milestone 21).

Inputs are frames of dates by assets. A value uses only its own bar and earlier
bars. Nothing here has a default for a choice that can change trades: the
conventions and the treatment of missing bars are always passed in.

Missing bars:
    skip     work on the bars that exist, as if the missing ones never happened
    restart  after a missing bar, wait for a full unbroken window again
"""

from __future__ import annotations

from collections.abc import Callable

import numpy as np
import pandas as pd

from quantforge.backtesting.contract import (
    Condition, Percent, Ref, StrategyContract, param_value,
)

MISSING_BARS = ("skip", "restart")
PRICE_EQUAL = 1e-12   # relative difference treated as the same price


def over_bars(column: pd.Series, compute: Callable[[pd.Series], pd.Series], missing: str) -> pd.Series:
    """Apply a one-series calculation under the chosen treatment of missing bars."""
    if missing not in MISSING_BARS:
        raise ValueError(f"missing_bars must be one of {MISSING_BARS}, got {missing!r}")
    present = column.notna()
    if not present.any():
        return column.astype(float)
    if missing == "skip":
        return compute(column[present]).reindex(column.index)
    runs = (~present).cumsum()[present]
    pieces = [compute(run) for _, run in column[present].groupby(runs)]
    return pd.concat(pieces).reindex(column.index)


def per_asset(frame: pd.DataFrame, compute: Callable[[pd.Series], pd.Series], missing: str) -> pd.DataFrame:
    return pd.DataFrame({c: over_bars(frame[c], compute, missing) for c in frame}, index=frame.index)


# ---------------------------------------------------------------------------
# One-series calculations
# ---------------------------------------------------------------------------


def _sma(period: int):
    return lambda s: s.rolling(period).mean()


def _highest(period: int):
    return lambda s: s.rolling(period).max()


def _lowest(period: int):
    return lambda s: s.rolling(period).min()


def _stdev(period: int, ddof: int):
    return lambda s: s.rolling(period).std(ddof=ddof)


def _pct_change(s: pd.Series) -> pd.Series:
    return s / s.shift(1) - 1


def _mean_abs_change(period: int):
    return lambda s: s.diff().abs().rolling(period).mean()


def _ema(period: int, start: str):
    """Smoothing 2/(period+1). The first value is reported after `period` bars."""

    def compute(s: pd.Series) -> pd.Series:
        out = pd.Series(np.nan, index=s.index)
        if len(s) < period:
            return out
        seeded = s.astype(float)
        if start == "average_of_first_period":
            seeded = seeded.iloc[period - 1:].copy()
            seeded.iloc[0] = s.iloc[:period].mean()
        smooth = seeded.ewm(alpha=2 / (period + 1), adjust=False).mean()
        out.loc[smooth.index] = smooth
        out.iloc[:period - 1] = np.nan
        return out

    return compute


_DDOF = {"sample": 1, "population": 0}


def _one_series(kind: str, period: int | None, conventions: dict[str, str]):
    if kind == "sma":
        return _sma(period)
    if kind == "highest":
        return _highest(period)
    if kind == "lowest":
        return _lowest(period)
    if kind == "mean_abs_change":
        return _mean_abs_change(period)
    if kind == "pct_change":
        return _pct_change
    if kind == "ema":
        return _ema(period, conventions["ema_start"])
    if kind == "stdev":
        return _stdev(period, _DDOF[conventions["volatility_divisor"]])
    raise ValueError(f"no compute function for indicator kind {kind!r}")


def compute_indicator(
    kind: str, inputs: list[pd.DataFrame], params: dict[str, float],
    conventions: dict[str, str], missing: str,
) -> pd.DataFrame:
    if kind in ("band_above", "band_below"):
        centre, width = inputs
        sign = 1 if kind == "band_above" else -1
        return centre + sign * params["factor"] * params["multiple"] * width
    if kind in ("min_of", "max_of"):
        pick = np.minimum if kind == "min_of" else np.maximum   # empty if either side is
        return pd.DataFrame(pick(inputs[0].to_numpy(float), inputs[1].to_numpy(float)),
                            index=inputs[0].index, columns=inputs[0].columns)
    period = int(params["period"]) if "period" in params else None
    return per_asset(inputs[0], _one_series(kind, period, conventions), missing)


def compute_indicators(
    contract: StrategyContract, fields: dict[str, pd.DataFrame], missing: str,
) -> dict[str, pd.DataFrame]:
    """Every series a contract names: its data fields and its indicators."""
    absent = set(contract.data.fields) - set(fields)
    if absent:
        raise ValueError(f"data fields not supplied: {sorted(absent)}")
    conventions = {c.case: c.rule for c in contract.conventions}
    series = dict(fields)

    def resolve(name: str, trail: tuple[str, ...]) -> pd.DataFrame:
        if name not in series:
            if name in trail:
                raise ValueError(f"indicators form a loop: {' -> '.join(trail + (name,))}")
            ind = contract.indicators[name]
            inputs = [resolve(i, trail + (name,)) for i in ind.inputs]
            params = {k: param_value(v) for k, v in ind.params.items()}
            series[name] = compute_indicator(ind.kind, inputs, params, conventions, missing)
        return series[name]

    for name in contract.indicators:
        resolve(name, ())
    return series


# ---------------------------------------------------------------------------
# Conditions
# ---------------------------------------------------------------------------

_COMPARE = {"gt": np.greater, "ge": np.greater_equal, "lt": np.less, "le": np.less_equal}


def evaluate(
    condition: Condition, series: dict[str, pd.DataFrame], missing: str,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """
    (true, known) per date and asset. Where an input has no value the answer is
    unknown and never true, including under "not".
    """
    def operand(arg: str | Ref, extra: int = 0) -> pd.DataFrame:
        ref = arg if isinstance(arg, Ref) else Ref(ref=arg)
        lag = ref.lag + extra
        frame = series[ref.ref]
        return per_asset(frame, lambda s: s.shift(lag), missing) if lag else frame

    def frame_of(values: np.ndarray, like: pd.DataFrame) -> pd.DataFrame:
        return pd.DataFrame(values, index=like.index, columns=like.columns)

    if condition.op in ("and", "or", "not"):
        parts = [evaluate(c, series, missing) for c in condition.args]
        known = parts[0][1]
        for _, k in parts[1:]:
            known = known & k
        if condition.op == "not":
            true = ~parts[0][0]
        else:
            true = parts[0][0]
            for t, _ in parts[1:]:
                true = (true & t) if condition.op == "and" else (true | t)
        return true & known, known

    crossing = condition.op.startswith("cross")
    op = {"cross_above": "gt", "cross_below": "lt"}.get(condition.op, condition.op)
    left, right = (operand(a) for a in condition.args)
    known = left.notna() & right.notna()
    true = frame_of(_COMPARE[op](left.to_numpy(float), right.to_numpy(float)), left)
    if crossing:
        before_left, before_right = (operand(a, 1) for a in condition.args)
        known = known & before_left.notna() & before_right.notna()
        was = frame_of(_COMPARE[op](before_left.to_numpy(float), before_right.to_numpy(float)), left)
        true = true & ~was
    return true & known, known


# ---------------------------------------------------------------------------
# Sizing, limits, stops
# ---------------------------------------------------------------------------


def fixed_weight(held: pd.DataFrame, weight: float) -> pd.DataFrame:
    return held.astype(float) * weight


def inverse_volatility(
    held: pd.DataFrame, volatility: pd.DataFrame, target: float, assets: pd.Series | int,
) -> pd.DataFrame:
    """
    weight = (target / N) / volatility for held assets. `assets` is N, fixed or
    per date. No position where volatility is missing or zero.
    """
    share = target / assets
    inverse = 1 / volatility.where(volatility > 0)
    weights = inverse.mul(share, axis=0) if isinstance(share, pd.Series) else inverse * share
    return weights.where(held, 0.0).fillna(0.0)


def cap_gross_exposure(weights: pd.DataFrame, cap: float) -> pd.DataFrame:
    """Where total absolute weight reaches the cap, scale every weight to it."""
    gross = weights.abs().sum(axis=1)
    factor = pd.Series(np.where(gross >= cap, cap / gross.where(gross > 0, 1.0), 1.0), index=gross.index)
    return weights.mul(factor, axis=0)


def next_stop(previous: np.ndarray, level: np.ndarray, side: str) -> np.ndarray:
    """A trailing stop only moves in the trade's favour. A missing level keeps the stop."""
    pick = np.fmax if side == "long" else np.fmin      # both ignore one missing value
    return pick(previous, level)


def stop_hit(close: np.ndarray, stop: np.ndarray, tie_rule: str, side: str) -> np.ndarray:
    """Is the close beyond the stop? `tie_rule` is the user's answer for equality."""
    if tie_rule not in ("stay_in_position", "exit"):
        raise ValueError(f"unknown stop tie rule {tie_rule!r}")
    # a stop computed from prices carries rounding: equal within it is "exactly on the stop"
    slack = np.abs(stop) * PRICE_EQUAL
    if tie_rule == "stay_in_position":
        return close < stop - slack if side == "long" else close > stop + slack
    return close <= stop + slack if side == "long" else close >= stop - slack
