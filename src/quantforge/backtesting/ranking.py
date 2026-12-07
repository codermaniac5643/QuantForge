# src/quantforge/backtesting/ranking.py
"""
Ranking strategies over a changing stock list: who may be chosen on a review
date, how they score, which are held and with what weights.

Every figure comes from a rules file. Each review uses only prices up to its
score date, the F&O list of its trade date and notices known by then.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Literal

import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, model_validator


class _Block(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Universe(_Block):
    most_traded: int = Field(gt=0)              # by average daily traded value
    window_months: int = Field(gt=0)            # ending on the score date
    series: list[str] = Field(min_length=1)     # first listed wins on a duplicate day
    exclude_names: str                          # regex on the security name: funds, not shares


class Eligibility(_Block):
    listed_months: int = Field(ge=0)
    months_after_break: int = Field(ge=0)       # after a demerger or scheme
    require_futures: bool                       # listed in F&O on the trade date


class Horizon(_Block):
    months: int = Field(gt=0)
    weight: float = Field(gt=0)


class Score(_Block):
    kind: Literal["momentum", "low_volatility"] = "momentum"
    horizons: list[Horizon] = Field(default_factory=list)   # momentum only
    volatility_months: int = Field(gt=0)
    periods_per_year: int = Field(gt=0)

    @model_validator(mode="after")
    def momentum_needs_horizons(self) -> "Score":
        if self.kind == "momentum" and not self.horizons:
            raise ValueError("a momentum score needs at least one horizon")
        return self


class Selection(_Block):
    count: int = Field(gt=0)
    always_in_rank: int = Field(ge=0)           # ranked this well: must be held
    keep_until_rank: int = Field(gt=0)          # held names ranked worse are removed

    @model_validator(mode="after")
    def ordered(self) -> "Selection":
        if not self.always_in_rank <= self.count <= self.keep_until_rank:
            raise ValueError("need always_in_rank <= count <= keep_until_rank")
        return self


class Weighting(_Block):
    method: Literal["score_times_traded_value", "equal", "inverse_volatility"]
    cap: float = Field(gt=0, le=1)
    # Shares traded less than the least traded member of a reference index are
    # capped lower. The reference is the headline index's members on the score date.
    low_turnover_cap: float | None = Field(default=None, gt=0, le=1)

    @property
    def needs_turnover_floor(self) -> bool:
        return self.low_turnover_cap is not None


class Schedule(_Block):
    trade_months: list[int] = Field(min_length=1)   # trade on the last trading day of these


class RankingRules(_Block):
    contract_id: str
    strategy_id: str
    variant: str
    title: str
    spec_id: str
    sources: list[str] = Field(min_length=1)        # where each rule or stand-in comes from
    universe: Universe
    eligibility: Eligibility
    score: Score
    selection: Selection
    weighting: list[Weighting] = Field(min_length=1)   # the first is the main case
    schedule: Schedule


class MixComponent(_Block):
    rules_file: str
    weight: float = Field(gt=0)
    rules: RankingRules | None = None     # filled when the file is loaded, so it is part of the fingerprint


class MixRules(_Block):
    """Several ranking strategies held side by side, each with a fixed share of the money."""
    contract_id: str
    strategy_id: str
    variant: str
    title: str
    spec_id: str
    sources: list[str] = Field(min_length=1)
    components: list[MixComponent] = Field(min_length=2)
    # The shares are restored at every review of any component.

    @model_validator(mode="after")
    def shares_make_one(self) -> "MixRules":
        if abs(sum(c.weight for c in self.components) - 1) > 1e-9:
            raise ValueError("the component weights must add up to 1")
        return self

    @classmethod
    def load(cls, path) -> "MixRules":
        import json
        from pathlib import Path

        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        for component in raw["components"]:
            component["rules"] = json.loads(Path(component["rules_file"]).read_text(encoding="utf-8"))
        return cls.model_validate(raw)


@dataclass(frozen=True)
class Review:
    score_date: pd.Timestamp      # last trading day of the month before the trade month
    trade_date: pd.Timestamp      # last trading day of the trade month


def reviews(
    days: pd.DatetimeIndex, rules: RankingRules, start: date, end: date,
    last_day_of: Callable[[pd.Period], pd.Timestamp | None] | None = None,
) -> list[Review]:
    """
    Reviews whose trade date lies in the range and that have a full year behind them.
    A month counts as finished when a later day exists in the data. For the newest
    month the data cannot say, so `last_day_of` (the trading calendar) is asked:
    on the last trading day itself the review is made.
    """
    series = pd.Series(days, index=days)
    ends = series.groupby(days.to_period("M")).max()
    longest = max([h.months for h in rules.score.horizons] + [rules.score.volatility_months])
    out = []
    for month, trade in ends.items():
        if month.month not in rules.schedule.trade_months or not (
                pd.Timestamp(start) <= trade <= pd.Timestamp(end)):
            continue
        if days.max().to_period("M") <= month and not (
                month == days.max().to_period("M") and last_day_of is not None
                and last_day_of(month) == days.max()):
            continue                                    # the month has not finished
        if month - 1 not in ends.index or month - 1 - longest not in ends.index:
            continue                                    # not enough history yet
        out.append(Review(ends[month - 1], trade))
    return out


def average_traded(panel: pd.DataFrame, review: Review, window_months: int,
                   exclude_names: str | None = None) -> pd.Series:
    """Average daily traded value over the window ending on the score date."""
    since = review.score_date - pd.DateOffset(months=window_months)
    window = panel[(panel.date > since) & (panel.date <= review.score_date)]
    if exclude_names:
        names = window.drop_duplicates("symbol", keep="last").set_index("symbol").security
        skipped = names.index[names.str.contains(exclude_names, flags=re.IGNORECASE, na=False)]
        window = window[~window.symbol.isin(skipped)]
    return window.groupby("symbol").value.sum() / panel[
        (panel.date > since) & (panel.date <= review.score_date)].date.nunique()


def most_traded(panel: pd.DataFrame, review: Review, rules: Universe) -> pd.Series:
    """Average daily traded value of the largest names in the window, largest first."""
    average = average_traded(panel, review, rules.window_months, rules.exclude_names)
    return average.sort_values(ascending=False, kind="stable").head(rules.most_traded)


def scores(
    prices: pd.DataFrame, review: Review, universe: pd.Series, rules: RankingRules,
    first_seen: pd.Series, futures: set[str] | None,
) -> tuple[pd.DataFrame, dict[str, str]]:
    """
    One row per eligible share, best first, and the reason each other share was
    left out. `prices` holds adjusted rows: date, symbol, close, break_after.
    """
    if rules.eligibility.require_futures and futures is None:
        raise ValueError(f"no F&O list for {review.trade_date.date()}")
    score_date, month = review.score_date, review.score_date.to_period("M")
    longest = max([h.months for h in rules.score.horizons] + [rules.score.volatility_months])
    since_vol = score_date - pd.DateOffset(months=rules.score.volatility_months)
    since_break = score_date - pd.DateOffset(months=rules.eligibility.months_after_break)
    listed_by = score_date - pd.DateOffset(months=rules.eligibility.listed_months)
    reach = (month - longest - 1).to_timestamp()
    history = prices[(prices.date >= min(reach, since_vol, since_break))
                     & (prices.date <= review.trade_date) & prices.symbol.isin(universe.index)]
    grouped = dict(tuple(history.groupby("symbol", sort=False)))
    rows, left_out = [], {}
    for symbol, traded_value in universe.items():
        own = grouped.get(symbol)
        if own is None:
            left_out[symbol] = "no prices"
            continue
        if first_seen[symbol] > listed_by:
            left_out[symbol] = "listed too recently"
            continue
        broke = own.date[own.break_after & (own.date > since_break)]
        if rules.eligibility.months_after_break and len(broke):
            left_out[symbol] = "demerger or scheme too recent"
            continue
        if rules.eligibility.require_futures and symbol not in futures:
            left_out[symbol] = "no futures"
            continue
        close = own[own.date <= score_date].set_index("date").close
        by_month = close.groupby(close.index.to_period("M")).last()
        needed = [month] + [month - h.months for h in rules.score.horizons]
        if any(m not in by_month.index for m in needed):
            left_out[symbol] = "no price in a month the score needs"
            continue
        logs = np.log(close).diff()[close.index > since_vol].dropna()
        volatility = float(logs.std(ddof=1) * np.sqrt(rules.score.periods_per_year)) if len(logs) > 1 else 0.0
        if not volatility > 0:
            left_out[symbol] = "no price movement to measure"
            continue
        row = {"symbol": symbol, "traded_value": float(traded_value), "volatility": volatility}
        for h in rules.score.horizons:
            row[f"ratio_{h.months}"] = (by_month[month] / by_month[month - h.months] - 1) / volatility
        rows.append(row)
    if len(rows) < 2:
        raise ValueError(f"fewer than two eligible shares on {score_date.date()}")
    table = pd.DataFrame(rows).set_index("symbol")
    if rules.score.kind == "low_volatility":
        table["score"] = 1 / table.volatility      # the calmest share ranks first
        return table, left_out
    total = sum(h.weight for h in rules.score.horizons)
    combined = 0.0
    for h in rules.score.horizons:
        ratio = table[f"ratio_{h.months}"]
        spread = ratio.std(ddof=0)
        z = (ratio - ratio.mean()) / spread if spread > 0 else ratio * 0.0
        combined = combined + z * h.weight / total
    table["z"] = combined
    table["score"] = np.where(combined >= 0, 1 + combined, 1 / (1 - combined.clip(upper=0)))
    return table, left_out


def ranked(table: pd.DataFrame, held: set[str]) -> pd.DataFrame:
    """Best first. Equal scores: a share already held, else the more traded one."""
    out = table.assign(held=table.index.isin(held))
    out = out.sort_values(["score", "held", "traded_value"], ascending=False, kind="stable")
    out["rank"] = np.arange(1, len(out) + 1)
    return out


def select(table: pd.DataFrame, held: set[str], rules: Selection) -> list[str]:
    """The top ranks go in; held names within the buffer stay; the best others fill up."""
    order = list(ranked(table, held).index)
    chosen = order[:rules.always_in_rank]
    chosen += [s for s in order[rules.always_in_rank:rules.keep_until_rank] if s in held]
    chosen = chosen[:rules.count]
    chosen += [s for s in order if s not in chosen][:rules.count - len(chosen)]
    return sorted(chosen, key=order.index)


def weights(
    table: pd.DataFrame, chosen: list[str], rules: Weighting, turnover_floor: float | None = None,
) -> pd.Series:
    """Weights summing to one, none above its cap; the excess is shared among the rest."""
    picked = table.loc[chosen]
    if rules.method == "score_times_traded_value":
        raw = picked.score * picked.traded_value
    elif rules.method == "inverse_volatility":
        raw = 1 / picked.volatility
    else:
        raw = pd.Series(1.0, index=picked.index)
    limit = pd.Series(rules.cap, index=picked.index)
    if rules.low_turnover_cap is not None:
        if turnover_floor is None:
            raise ValueError("no turnover floor was given for the low turnover cap")
        limit[picked.traded_value < turnover_floor] = min(rules.cap, rules.low_turnover_cap)
    if limit.sum() < 1 - 1e-12:
        raise ValueError(f"{len(raw)} shares cannot fill the portfolio under their caps")
    out = raw / raw.sum()
    capped = pd.Series(False, index=out.index)
    while (over := (out > limit + 1e-12) & ~capped).any():
        capped |= over
        out[capped] = limit[capped]
        free = ~capped
        if not free.any():
            break
        out[free] = raw[free] / raw[free].sum() * (1 - limit[capped].sum())
    return out
