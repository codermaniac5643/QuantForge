# src/quantforge/backtesting/metrics.py
"""
Performance figures, computed the way a named convention says, and the trade
log of whole positions. Returns, volatility and drawdown are decimals; a
drawdown is a positive size.
"""

from __future__ import annotations

from typing import Literal

import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field

from quantforge.backtesting.data.prepare import month_end
from quantforge.backtesting.engine import SimulationResult


class Convention(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sampling: Literal["daily", "monthly"]
    periods_per_year: int = Field(gt=0)
    sharpe: Literal["mean_over_volatility", "excess_return_over_volatility"]
    source: str = Field(min_length=10)
    # allowed difference from the paper: points for returns and drawdown
    tolerance: dict[str, float] = Field(default_factory=dict)


def sampled(series: pd.Series, start_value: float, sampling: str) -> pd.Series:
    """
    The starting value followed by the value at the end of each period. The
    first bar is the starting point, so a cost paid on it counts in period one.
    A final unfinished month is left out.
    """
    points = series if sampling == "daily" else month_end(series.to_frame("v"))["v"]
    if len(points) and points.index[0] == series.index[0]:
        points = points.iloc[1:]
    return pd.concat([pd.Series([start_value], index=series.index[:1]), points])


def performance(
    equity: pd.Series, capital: float, convention: Convention, lend_rate: pd.Series | None,
) -> dict[str, float | None]:
    values = sampled(equity, capital, convention.sampling).to_numpy(float)
    periods = len(values) - 1
    per_year = convention.periods_per_year
    empty = dict.fromkeys(("annual_return", "volatility", "sharpe_ratio", "max_drawdown"))
    if periods < 2:
        return {**empty, "periods": periods}
    returns = values[1:] / values[:-1] - 1
    growth = values[-1] / values[0]
    annual = growth ** (per_year / periods) - 1 if growth > 0 else -1.0
    volatility = float(returns.std(ddof=1) * np.sqrt(per_year))
    if convention.sharpe == "mean_over_volatility":
        top: float | None = float(returns.mean() * per_year)
    elif lend_rate is None:
        top = None                      # no cash series to subtract
    else:
        index = (1 + lend_rate.reindex(equity.index).fillna(0.0)).cumprod()
        cash = sampled(index, 1.0, convention.sampling).to_numpy(float)
        top = float(annual - (cash[-1] ** (per_year / periods) - 1))
    peak = np.maximum.accumulate(values)
    return {
        "annual_return": float(annual),
        "volatility": volatility,
        "sharpe_ratio": top / volatility if top is not None and volatility > 0 else None,
        "max_drawdown": float((1 - values / peak).max()),
        "periods": periods,
    }


def yearly_returns(equity: pd.Series, capital: float) -> dict[str, float]:
    ends = equity.groupby(equity.index.year).last()
    before = ends.shift(1).fillna(capital)
    return {str(year): float(value) for year, value in (ends / before - 1).items()}


_TRIP_COLUMNS = ["asset", "entry_date", "exit_date", "open", "entry_price", "exit_price", "price_move",
                 "money_bought", "profit", "return_on_money_bought", "bars_held", "exit_reason"]


def round_trips(result: SimulationResult) -> pd.DataFrame:
    """
    One line per position, from first purchase to the sale that closed it.
    Resizing in between is included in the money bought and the profit. An open
    position is valued at its last price.
    """
    trades = result.trades
    if trades.empty:
        return pd.DataFrame(columns=_TRIP_COLUMNS)
    t = trades.reset_index(drop=True)
    t = t.iloc[np.argsort(t.asset.to_numpy(), kind="stable")].reset_index(drop=True)
    before = t.groupby("asset").units_after.shift(1).fillna(0.0)
    t["trip"] = (before == 0).cumsum()
    t["bought"] = t.value.where(t.units > 0, 0.0)
    grouped = t.groupby("trip", sort=False)
    first, last = grouped.head(1).set_index("trip"), grouped.tail(1).set_index("trip")
    totals = grouped[["bought", "value", "cost"]].sum()
    still_open = last.units_after != 0
    marks = result.open_positions.set_index("asset")
    left = last.asset.map(marks.value).where(still_open, 0.0).astype(float)
    exit_price = last.price.where(~still_open, last.asset.map(marks.price)).astype(float)
    profit = left - totals.value - totals.cost
    bar = pd.Series(np.arange(len(result.equity)), index=result.equity.index)
    exit_bar = bar.reindex(last.date).to_numpy()
    exit_bar = np.where(still_open, len(bar) - 1, exit_bar)
    table = pd.DataFrame({
        "asset": first.asset, "entry_date": first.date,
        "exit_date": last.date.where(~still_open), "open": still_open,
        "entry_price": first.price, "exit_price": exit_price,
        "price_move": exit_price / first.price - 1,
        "money_bought": totals.bought, "profit": profit,
        "return_on_money_bought": profit / totals.bought,
        "bars_held": exit_bar - bar.reindex(first.date).to_numpy(),
        "exit_reason": last.reason.where(~still_open, "still open"),
    })
    return table.sort_values(["entry_date", "asset"], kind="stable").reset_index(drop=True)[_TRIP_COLUMNS]


def activity(result: SimulationResult, trips: pd.DataFrame, per_year_bars: float) -> dict:
    closed = trips[~trips.open.astype(bool)] if len(trips) else trips
    wins, losses = closed[closed.profit > 0], closed[closed.profit <= 0]
    gross = result.weights.abs().sum(axis=1)
    years = max(len(result.equity) / per_year_bars, 1e-9)
    mean = lambda s: float(s.mean()) if len(s) else None
    return {
        "positions_closed": int(len(closed)),
        "positions_open": int(len(trips) - len(closed)),
        "win_rate": len(wins) / len(closed) if len(closed) else None,
        "average_winning_move": mean(wins.price_move),
        "average_losing_move": mean(losses.price_move),
        "average_bars_held": mean(closed.bars_held),
        "average_invested": float(gross.mean()),
        "most_invested": float(gross.max()),
        "turnover_per_year": float(result.trades.value.abs().sum() / result.equity.mean() / years)
        if len(result.trades) else 0.0,
        "costs_paid": float(result.costs.sum()),
        "interest": float(result.interest.sum()),
        "final_equity": float(result.equity.iloc[-1]),
        "exits_by_reason": {str(k): int(v) for k, v in closed.exit_reason.value_counts().sort_index().items()},
    }
