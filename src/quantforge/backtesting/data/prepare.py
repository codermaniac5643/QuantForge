# src/quantforge/backtesting/data/prepare.py
"""
Preparing checked data for the engine. Every function that invents or hides
something returns a mask saying where, and none has a default limit.
"""

from __future__ import annotations

import pandas as pd

_BASE_LEVEL = 100.0


def price_index(returns: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """
    Price levels built from returns, from a base of 100 before the first return.

    Returns (prices, gaps). A bar with no return has no price (NaN) and is True
    in `gaps`; the series continues from the last price, so the missing period's
    move is unknown. Bars before a series starts are not gaps.
    """
    started = returns.notna().cummax()
    prices = _BASE_LEVEL * (1 + returns.fillna(0)).cumprod()
    return prices.where(returns.notna()), started & returns.isna()


def forward_fill(levels: pd.DataFrame, max_bars: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    """
    Carry a price across a hole of at most `max_bars` bars inside a series.
    Never before it starts or after it ends. Returns (filled, mask); the engine
    must not trade on a masked bar.
    """
    if max_bars < 0:
        raise ValueError("max_bars cannot be negative")
    inside = levels.notna().cummax() & levels.notna()[::-1].cummax()[::-1] & levels.isna()
    filled = levels.ffill(limit=max_bars) if max_bars else levels
    result = levels.mask(inside, filled)
    return result, inside & result.notna()


def month_end(levels: pd.DataFrame) -> pd.DataFrame:
    """
    Each month's closing level per series (its last value in the month), dated
    on the data's last day of that month. A final month the data does not reach
    the end of is dropped: it has no month-end close yet.
    """
    if levels.empty:
        return levels
    months = levels.index.to_period("M")
    closes = levels.groupby(months).last()
    closes.index = pd.DatetimeIndex(levels.index.to_series().groupby(months).max(), name="date")
    final = levels.index[-1]
    if final < final + pd.offsets.BMonthEnd(0):
        closes = closes.iloc[:-1]
    return closes


def align(frames: list[pd.DataFrame]) -> pd.DataFrame:
    """Side by side on the union of dates. A market holiday stays empty."""
    joined = pd.concat(frames, axis=1, join="outer").sort_index()
    if joined.columns.has_duplicates:
        raise ValueError("the same series name appears twice")
    return joined
