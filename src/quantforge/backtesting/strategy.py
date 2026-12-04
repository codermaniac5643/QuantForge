# src/quantforge/backtesting/strategy.py
"""
Turns a contract into the engine's `decide` function (Milestone 23).

Signals, stop levels and volatility are computed for all dates first; each
value uses only its own bar and earlier ones. The decision then walks the bars:

    exits    exit rule, trailing stop (against the previous bar's level), and
             the capital-at-risk stop (from the price paid). Its emergency level
             rests in the market and is carried out by the engine
             (`resting_stop`)
    entries  only for assets not held, with every input known; never on the
             bar an asset is sold
    sizing   for new positions, and for held ones on rebalance bars
    cap      all wanted weights scaled together when gross exposure reaches it

Whether a position exists is read from the account, so a rejected or delayed
order is never assumed to have happened. Long only.

`stop_start` is the user's choice when a trailing stop meets a delayed fill:
    signal_bar  the stop is set on the signal day and can sell from the fill day
    fill_bar    the stop is set on the day of the fill and can sell from the next
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quantforge.backtesting.capabilities import (
    compute_indicators, evaluate, next_stop, stop_hit,
)
from quantforge.backtesting.checker import open_conventions, open_ties
from quantforge.backtesting.contract import (
    Condition, RiskStop, StrategyContract, TrailingStop, param_value,
)
from quantforge.backtesting.data.prepare import month_end
from quantforge.backtesting.engine import FILL_MODES, Order, View

STOP_START = ("signal_bar", "fill_bar")

_EXPOSURE_COLUMNS = ["date", "gross_wanted", "gross_ordered"]


class StrategyError(ValueError):
    """The contract cannot be run as written, or a choice is missing."""


def _with_tie(condition: Condition, rule: str, side: str) -> Condition:
    """The user's answer to an exact tie between complementary entry and exit rules."""
    if rule != side:     # "keep_current_state" leaves both comparisons strict
        return condition
    loosen = {"gt": "ge", "lt": "le"}
    return Condition(op=loosen.get(condition.op, condition.op), args=condition.args)


def _check_supported(contract: StrategyContract) -> None:
    if contract.bar == "1min":
        raise StrategyError("1min contracts run on the intraday engine (intraday.py)")
    pending = open_ties(contract) + open_conventions(contract)
    pending += [d.id for d in contract.decisions if d.status != "accepted"]
    if pending:
        raise StrategyError(f"the contract still has open questions: {', '.join(pending)}")
    if contract.long is None or contract.short is not None:
        raise StrategyError("short positions are not supported yet")
    schedule = contract.schedule
    if schedule.evaluate == "month_end" and schedule.rebalance == "every_bar":
        raise StrategyError("rebalancing more often than signals are checked is not supported yet")
    if contract.limits and schedule.rebalance != schedule.evaluate:
        raise StrategyError("an exposure cap with positions left unchanged is not supported yet")


class ContractStrategy:
    """
    `fields` are the contract's data fields on the data's own frequency, with
    all history available for warmup. `trading_dates` are the bars the engine
    will walk, and `assets` its column order.
    """

    def __init__(
        self, contract: StrategyContract, fields: dict[str, pd.DataFrame], *,
        frequency: str, trading_dates: pd.DatetimeIndex, assets: list[str],
        fill_mode: str, missing_bars: str, stop_start: str | None = None,
    ) -> None:
        _check_supported(contract)
        if fill_mode not in FILL_MODES:
            raise StrategyError(f"fill mode must be one of {FILL_MODES}")
        trailing = next((s for s in contract.stops if isinstance(s, TrailingStop)), None)
        risk = next((s for s in contract.stops if isinstance(s, RiskStop)), None)
        if trailing and fill_mode != "signal_close" and stop_start not in STOP_START:
            raise StrategyError(
                f"with {fill_mode} fills, choose where the trailing stop starts "
                f"(stop_start: {' or '.join(STOP_START)})")
        if contract.universe.assets and sorted(assets) != sorted(contract.universe.assets):
            raise StrategyError(f"the contract trades {contract.universe.assets}, not {assets}")
        absent = [a for f in fields.values() for a in assets if a not in f.columns]
        if absent:
            raise StrategyError(f"no data for: {', '.join(sorted(set(absent)))}")

        fields = {name: frame[assets] for name, frame in fields.items()}
        if contract.bar == "1mo" and frequency == "1d":
            fields = {name: month_end(frame) for name, frame in fields.items()}
        elif contract.bar != frequency:
            raise StrategyError(f"contract bars are {contract.bar}, the data is {frequency}")

        series = compute_indicators(contract, fields, missing_bars)
        close = fields["close"]
        dates = close.index
        self.assets = assets
        self.dates = dates
        shape = close.shape

        ties = {t.case: t.rule for t in contract.ties}
        entry, leave = contract.long.entry.when, contract.long.exit and contract.long.exit.when
        if "entry_exit_equality" in ties:
            entry = _with_tie(entry, ties["entry_exit_equality"], "enter")
            leave = _with_tie(leave, ties["entry_exit_equality"], "exit")
        self._enter = evaluate(entry, series, missing_bars)[0].to_numpy(bool)
        self._leave = (evaluate(leave, series, missing_bars)[0].to_numpy(bool)
                       if leave else np.zeros(shape, bool))
        self._close = close.to_numpy(float)
        self._level = series[trailing.level].to_numpy(float) if trailing else None
        self._stop_tie = ties.get("stop_equality")
        self._risk_tie = ties.get("risk_stop_equality")
        self._risk = param_value(risk.risk) if risk else None
        self._touch = (param_value(risk.touch_risk)
                       if risk and risk.touch_risk is not None else None)
        self._set_stop_at_signal = fill_mode == "signal_close" or stop_start == "signal_bar"
        self.trailing = np.full(shape[1], np.nan)

        count = (close.notna().sum(axis=1).to_numpy(float)
                 if contract.universe.weights_use_available_assets
                 else np.full(shape[0], float(shape[1])))
        params = {k: param_value(v) for k, v in contract.sizing.params.items()}
        if contract.sizing.kind == "fixed_weight":
            self._size = np.full(shape, params["weight"])
            self._sizable = np.ones(shape, bool)
        elif contract.sizing.kind == "inverse_volatility":
            volatility = series[contract.sizing.volatility].to_numpy(float)
            self._sizable = np.nan_to_num(volatility) > 0
            share = params["target"] / np.maximum(count, 1)[:, None]
            self._size = np.where(self._sizable, share / np.where(self._sizable, volatility, 1.0), 0.0)
        else:
            raise StrategyError(f"sizing {contract.sizing.kind!r} is not built")
        caps = [param_value(limit.params["cap"]) for limit in contract.limits]
        self._cap = min(caps) if caps else None

        inside = dates[(dates >= trading_dates[0]) & (dates <= trading_dates[-1])]
        stray = inside.difference(trading_dates)
        if len(stray):
            raise StrategyError(f"signal dates are not trading dates, first: {stray[0].date()}")
        month_ends = month_end(close).index
        self._evaluate = set(dates if contract.schedule.evaluate == "every_bar" else month_ends)
        self._rebalance = {"every_bar": set(dates), "month_end": set(month_ends),
                           "never": set()}[contract.schedule.rebalance]
        self._row = {date: i for i, date in enumerate(dates)}
        self._exposure: list[tuple] = []

    @property
    def resting_stop(self):
        """The emergency level for the engine, or None."""
        if self._touch is None:
            return None

        def level(price: np.ndarray, weight: np.ndarray) -> np.ndarray:
            at = price * (1 - self._touch / weight)
            return np.where(at > 0, at, np.nan)

        return level

    @property
    def exposure(self) -> pd.DataFrame:
        """Gross exposure wanted and ordered on each bar with orders."""
        return pd.DataFrame(self._exposure, columns=_EXPOSURE_COLUMNS)

    def _stops(self, i: int, view: View, held: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """(trailing stop hit, risk stop hit) at this close; moves the trailing stop."""
        close = self._close[i]
        none = np.zeros(len(held), bool)
        trail_hit, risk_hit = none, none
        risk_level = np.full(len(held), np.nan)
        if self._risk is not None:
            risk_level = view.entry_price * (1 - self._risk / view.entry_weight)
            risk_level = np.where(risk_level > 0, risk_level, np.nan)  # too small to need a stop
            risk_hit = held & stop_hit(close, risk_level, self._risk_tie, "long")
        if self._level is not None:
            self.trailing[~held] = np.nan
            before = self.trailing.copy()
            active = held & ~np.isnan(before)
            trail_hit = active & stop_hit(close, before, self._stop_tie, "long")
            level = self._level[i]
            self.trailing = np.where(
                active, next_stop(before, level, "long"), np.where(held, level, np.nan))
            # where both stops are hit, the higher one was reached first
            both = trail_hit & risk_hit
            trail_hit = trail_hit & ~(both & (risk_level > before))
            risk_hit = risk_hit & ~(both & (risk_level <= before))
        return trail_hit, risk_hit

    def __call__(self, view: View) -> Order | None:
        date = view.date
        if date not in self._evaluate:
            return None
        i = self._row[date]
        close = self._close[i]
        priced = ~np.isnan(close)
        held = view.units > 0

        rule = held & self._leave[i]
        trail_hit, risk_hit = self._stops(i, view, held)
        sell = rule | trail_hit | risk_hit

        buy = ~held & ~view.stopped & priced & self._enter[i] & self._sizable[i]
        if (buy & self._leave[i]).any():
            raise StrategyError(f"{date}: entry and exit are both true; the contract does not say which wins")
        if self._level is not None:
            buy &= ~np.isnan(self._level[i])
            if self._set_stop_at_signal:
                self.trailing = np.where(buy, self._level[i], self.trailing)

        keep = held & ~sell
        resize = priced & (buy | (keep & (date in self._rebalance)))
        targets = np.full(len(held), np.nan)
        targets[sell] = 0.0
        targets[resize] = self._size[i][resize]

        if resize.any():
            wanted = float(targets[resize].sum())
            frozen = float(np.abs(view.weights[keep & ~priced]).sum())   # cannot be traded today
            gross = wanted + frozen
            if self._cap is not None and wanted > 0 and gross >= self._cap:
                targets[resize] *= max(self._cap - frozen, 0.0) / wanted
            self._exposure.append((date, gross, float(targets[resize].sum()) + frozen))

        if np.isnan(targets).all():
            return None
        reasons = {int(n): "rebalance" for n in np.flatnonzero(resize & keep)}
        reasons |= {int(n): "entry" for n in np.flatnonzero(buy)}
        for n in np.flatnonzero(sell):
            causes = (("exit_rule", rule), ("trailing_stop", trail_hit), ("risk_stop", risk_hit))
            reasons[int(n)] = "+".join(name for name, hit in causes if hit[n])
        return Order(targets, reasons)
