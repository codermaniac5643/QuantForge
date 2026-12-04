# src/quantforge/backtesting/intraday.py
"""
Intraday backtesting on one instrument: values at each decision time, then a
day-by-day simulation, long or short, flat at the close. No strategy rules are
built in; they come from the contract.

Time: a bar stamped HH:MM covers that minute. A decision at time T may use only
bars stamped before T; its price is the close of the last of them.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Literal

import numpy as np
import pandas as pd

from quantforge.backtesting.capabilities import PRICE_EQUAL, evaluate
from quantforge.backtesting.contract import RiskStop, StrategyContract, param_value
from quantforge.backtesting.costs import CostModel

_MINUTE = timedelta(minutes=1)


class IntradayError(ValueError):
    """The intraday run cannot go ahead."""


@dataclass(frozen=True)
class DataRules:
    """The user's choices about imperfect minute data; none has a default."""

    day_open: Literal["first_bar_open", "first_bar_close"]
    vwap_first_bar: Literal["typical_price", "close"]
    min_session_bars: int            # shorter days are special sessions and are skipped
    missing_decision_bar: Literal["last_price", "no_decision"]


@dataclass(frozen=True)
class Sessions:
    days: list[pd.Timestamp]
    bars: list[pd.DataFrame]         # one per regular day: open high low close volume, indexed by time
    skipped: list[str]


def split_sessions(frame: pd.DataFrame, open_time: str, close_time: str, rules: DataRules) -> Sessions:
    """Regular days only, each limited to the contract's trading hours."""
    if frame.time.duplicated().any() or not frame.time.is_monotonic_increasing:
        raise IntradayError("minute bars must be unique and in time order")
    if (frame[["open", "high", "low", "close"]] <= 0).any().any():
        raise IntradayError("zero or negative prices")
    clock = frame.time.dt.strftime("%H:%M")
    inside = frame[(clock >= open_time) & (clock < close_time)]
    days, bars, skipped = [], [], []
    for day, group in inside.groupby(inside.time.dt.normalize(), sort=True):
        if len(group) < rules.min_session_bars:
            skipped.append(day.date().isoformat())
            continue
        days.append(day)
        bars.append(group.set_index("time")[["open", "high", "low", "close", "volume"]])
    if not days:
        raise IntradayError("no regular session in the data")
    return Sessions(days, bars, skipped)


def decision_times(contract: StrategyContract) -> list[str]:
    session = contract.session
    out = []
    for hour in range(24):
        for minute in sorted(set(session.decision_minutes)):
            clock = f"{hour:02d}:{minute:02d}"
            if session.first_decision <= clock < session.close:
                out.append(clock)
    return out


@dataclass(frozen=True)
class Grid:
    """One row per (day, decision time)."""

    times: pd.DatetimeIndex
    series: dict[str, pd.DataFrame]
    missing_decision_bars: int


def build_grid(contract: StrategyContract, sessions: Sessions, rules: DataRules) -> Grid:
    asset = contract.universe.assets[0]
    clocks = decision_times(contract)
    n_days, n_times = len(sessions.days), len(clocks)
    price = np.full((n_days, n_times), np.nan)
    vwap = np.full((n_days, n_times), np.nan)
    day_open = np.empty(n_days)
    day_close = np.empty(n_days)
    missing = 0
    for d, (day, bars) in enumerate(zip(sessions.days, sessions.bars)):
        day_open[d] = bars.open.iloc[0] if rules.day_open == "first_bar_open" else bars.close.iloc[0]
        day_close[d] = bars.close.iloc[-1]
        typical = ((bars.high + bars.low + bars.close) / 3).to_numpy(float, copy=True)
        if rules.vwap_first_bar == "close":
            typical[0] = bars.close.iloc[0]
        volume = bars.volume.to_numpy(float)
        total_value, total_volume = np.cumsum(typical * volume), np.cumsum(volume)
        for t, clock in enumerate(clocks):
            moment = day + pd.Timedelta(f"{clock}:00")
            count = int(bars.index.searchsorted(moment, side="left"))   # bars before the decision
            if not count:
                continue
            if bars.index[count - 1] != moment - _MINUTE:
                missing += 1
                if rules.missing_decision_bar == "no_decision":
                    continue
            price[d, t] = bars.close.iloc[count - 1]
            if total_volume[count - 1] > 0:
                vwap[d, t] = total_value[count - 1] / total_volume[count - 1]

    times = pd.DatetimeIndex([day + pd.Timedelta(f"{c}:00") for day in sessions.days for c in clocks],
                             name="time")

    def frame(values: np.ndarray) -> pd.DataFrame:
        if values.ndim == 1:
            values = np.repeat(values[:, None], n_times, axis=1)
        return pd.DataFrame({asset: values.reshape(-1)}, index=times)

    def table(name: str) -> np.ndarray:
        return series[name][asset].to_numpy(float).reshape(n_days, n_times)

    series: dict[str, pd.DataFrame] = {"close": frame(price)}

    def compute(name: str) -> None:
        if name in series:
            return
        ind = contract.indicators[name]
        for needed in ind.inputs:
            compute(needed)
        p = {k: param_value(v) for k, v in ind.params.items()}
        if ind.kind == "session_open":
            out = day_open
        elif ind.kind == "previous_session_close":
            out = np.concatenate([[np.nan], day_close[:-1]])
        elif ind.kind == "time_of_day_abs_move":
            at_time, opened = table(ind.inputs[0]), table(ind.inputs[1])
            move = pd.DataFrame(np.abs(at_time / opened - 1))
            period = int(p["period"])
            out = move.shift(1).rolling(period, min_periods=period).mean().to_numpy()
        elif ind.kind in ("gap_band_upper", "gap_band_lower"):
            opened, before, move = (table(i) for i in ind.inputs)
            known = ~np.isnan(before)
            if ind.kind == "gap_band_upper":
                out = np.where(known, np.maximum(opened, before) * (1 + p["multiplier"] * move), np.nan)
            else:
                out = np.where(known, np.minimum(opened, before) * (1 - p["multiplier"] * move), np.nan)
        elif ind.kind == "session_vwap":
            out = vwap
        elif ind.kind == "daily_return_stdev":
            returns = pd.Series(day_close).pct_change()
            period = int(p["period"])
            out = returns.shift(1).rolling(period, min_periods=period).std(ddof=1).to_numpy()
        elif ind.kind in ("min_of", "max_of"):
            left, right = (table(i) for i in ind.inputs)
            out = (np.minimum if ind.kind == "min_of" else np.maximum)(left, right)   # NaN stays NaN
        else:
            raise IntradayError(f"indicator {ind.kind!r} is not built for 1min bars")
        series[name] = frame(out)

    for name in contract.indicators:
        compute(name)
    return Grid(times, series, missing)


@dataclass(frozen=True)
class RiskLevels:
    risk: float                  # share of capital: sells on a decision price beyond the level
    touch: float | None          # share of capital: sells as soon as a minute touches the level
    exact_touch_exits: bool      # for the decision-price level


@dataclass(frozen=True)
class Signals:
    """Per day and decision time, plus per day sizing."""

    clocks: list[str]
    price: np.ndarray            # (days, times)
    enter_long: np.ndarray
    enter_short: np.ndarray
    exit_long: np.ndarray
    exit_short: np.ndarray
    leverage: np.ndarray         # (days,) equity multiple for a position; NaN: no trade that day
    reference: np.ndarray        # (days,) price used to turn money into units
    risk_long: RiskLevels | None = None
    risk_short: RiskLevels | None = None


def make_signals(contract: StrategyContract, grid: Grid, days: int, cap: float | None) -> Signals:
    """`cap` replaces the contract's leverage cap for a comparison run; None keeps it."""
    asset = contract.universe.assets[0]
    clocks = decision_times(contract)
    shape = (days, len(clocks))

    def values(frame: pd.DataFrame) -> np.ndarray:
        return frame[asset].to_numpy().reshape(shape)

    def rule(side: str, which: str) -> np.ndarray:
        chosen = getattr(contract, side)
        part = getattr(chosen, which) if chosen else None
        if part is None:
            return np.zeros(shape, bool)
        return values(evaluate(part.when, grid.series, "skip")[0]).astype(bool)

    sizing = contract.sizing
    if sizing.kind != "volatility_target":
        raise IntradayError(f"sizing {sizing.kind!r} is not built for 1min bars")
    target = param_value(sizing.params["target"])
    limit = cap if cap is not None else param_value(sizing.params["cap"])
    volatility = values(grid.series[sizing.volatility]).astype(float)[:, 0]
    with np.errstate(divide="ignore", invalid="ignore"):
        leverage = np.where(volatility > 0, np.minimum(limit, target / volatility), np.nan)
    opens = [n for n, i in contract.indicators.items() if i.kind == "session_open"]
    if len(opens) != 1:
        raise IntradayError("volatility_target sizing needs exactly one session_open series")
    reference = values(grid.series[opens[0]]).astype(float)[:, 0]
    ties = {t.case: t.rule for t in contract.ties}

    def levels(side: str) -> RiskLevels | None:
        stop = next((s for s in contract.stops if isinstance(s, RiskStop) and s.side == side), None)
        if stop is None:
            return None
        return RiskLevels(param_value(stop.risk),
                          None if stop.touch_risk is None else param_value(stop.touch_risk),
                          ties.get("risk_stop_equality") == "exit")

    if any(s.kind != "capital_at_risk" for s in contract.stops):
        raise IntradayError("only capital-at-risk stops are built for 1min bars; use exit conditions")
    return Signals(clocks, values(grid.series["close"]).astype(float), rule("long", "entry"),
                   rule("short", "entry"), rule("long", "exit"), rule("short", "exit"),
                   leverage, reference, levels("long"), levels("short"))


@dataclass(frozen=True)
class IntradayResult:
    equity: pd.Series            # at the end of each simulated day
    trades: pd.DataFrame         # every order
    trips: pd.DataFrame          # one per position
    status: str                  # BACKTESTED or RUINED


_TRADE_COLUMNS = ["time", "units", "price", "cost", "reason"]
_TRIP_COLUMNS = ["entry_time", "exit_time", "side", "units", "entry_price", "exit_price",
                 "profit", "cost", "price_move", "exit_reason"]


def simulate_intraday(
    sessions: Sessions, signals: Signals, *, start: int, capital: float, costs: CostModel,
    fill_mode: str, check: Callable[[float, float, str], None] | None = None,
) -> IntradayResult:
    """
    `start` is the first day traded. `signal_close` fills at the decision price;
    `next_close` fills at the close of the minute that begins at the decision.
    """
    if fill_mode not in ("signal_close", "next_close"):
        raise IntradayError("fill mode must be signal_close or next_close")
    cash = float(capital)
    trades: list[dict] = []
    trips: list[dict] = []
    equity: dict[pd.Timestamp, float] = {}
    status = "BACKTESTED"

    for d in range(start, len(sessions.days)):
        day, bars = sessions.days[d], sessions.bars[d]
        stamps = bars.index
        open_, high, low, close = (bars[c].to_numpy(float) for c in ("open", "high", "low", "close"))
        start_equity = cash
        leverage, reference = signals.leverage[d], signals.reference[d]
        units_per_position = (int(np.floor(start_equity * leverage / reference))
                              if np.isfinite(leverage) and np.isfinite(reference) else 0)
        position, entry = 0, None           # entry: the open trip
        first_trip = len(trips)

        def order(time: pd.Timestamp, units: float, price: float, reason: str) -> float:
            nonlocal cash
            cost = float(costs.charge(np.array([units]), np.array([price]))[0])
            cash -= units * price + cost
            trades.append({"time": time, "units": units, "price": price, "cost": cost, "reason": reason})
            return cost

        def leave(time: pd.Timestamp, price: float, reason: str) -> None:
            nonlocal position, entry
            held = position * entry["units"]
            cost = order(time, -held, price, reason)
            total = entry["cost"] + cost
            trips.append({
                "entry_time": entry["time"], "exit_time": time,
                "side": "long" if position > 0 else "short", "units": entry["units"],
                "entry_price": entry["price"], "exit_price": price,
                "profit": held * (price - entry["price"]) - total, "cost": total,
                "price_move": position * (price / entry["price"] - 1), "exit_reason": reason})
            position, entry = 0, None

        def enter(time: pd.Timestamp, side: int, price: float, bar: int) -> None:
            nonlocal position, entry
            if units_per_position <= 0:
                return
            cost = order(time, side * units_per_position, price, "entry")
            position = side
            entry = {"time": time, "price": price, "units": units_per_position, "cost": cost, "bar": bar,
                     "weight": units_per_position * price / start_equity}

        def level(share: float) -> float:
            return entry["price"] * (1 - position * share / entry["weight"])

        decisions = {}
        for t, clock in enumerate(signals.clocks):
            moment = day + pd.Timedelta(f"{clock}:00")
            count = int(stamps.searchsorted(moment, side="left"))
            if count and np.isfinite(signals.price[d, t]):
                # the last bar before the decision; the fill bar for next_close is the one after
                decisions[count - 1] = t
        pending: tuple[int, int, str] | None = None     # (bar, wanted side, exit reason)

        def move_to(wanted: int, reason: str, price: float, bar: int) -> None:
            if position and position != wanted:
                leave(stamps[bar], price, reason)
            if wanted and position != wanted:
                enter(stamps[bar], wanted, price, bar)

        for i in range(len(bars)):
            levels = (signals.risk_long if position > 0 else signals.risk_short) if position else None
            if levels and levels.touch is not None and i > entry["bar"]:
                stop = level(levels.touch)
                slack = stop * PRICE_EQUAL
                gap = open_[i] <= stop + slack if position > 0 else open_[i] >= stop - slack
                touched = low[i] <= stop + slack if position > 0 else high[i] >= stop - slack
                if gap or touched:
                    leave(stamps[i], open_[i] if gap else stop,
                          "emergency_stop_gap" if gap else "emergency_stop")
            if pending and i >= pending[0]:
                move_to(pending[1], pending[2], close[i], i)
                pending = None
            if i in decisions:
                t = decisions[i]
                price = signals.price[d, t]
                wanted, reason, closed = position, "", 0
                if position:
                    own = signals.exit_long if position > 0 else signals.exit_short
                    levels = signals.risk_long if position > 0 else signals.risk_short
                    breached = False
                    if levels:
                        stop = level(levels.risk)
                        beyond = position * (stop - price)          # positive: past the stop
                        breached = (beyond > stop * PRICE_EQUAL
                                    or (levels.exact_touch_exits and abs(beyond) <= stop * PRICE_EQUAL))
                    if own[d, t] or breached:
                        reason = ("exit_rule_and_capital_stop" if own[d, t] and breached
                                  else "exit_rule" if own[d, t] else "capital_stop")
                        closed, wanted = position, 0
                if not wanted:
                    long_, short_ = bool(signals.enter_long[d, t]), bool(signals.enter_short[d, t])
                    if long_ and short_:
                        raise IntradayError(f"long and short entries both true at {day.date()} {signals.clocks[t]}")
                    side = 1 if long_ else -1 if short_ else 0
                    if side != closed:                # no re-entry at the decision that closed it
                        wanted = side
                if wanted != position:
                    if fill_mode == "signal_close":
                        move_to(wanted, reason, price, i)
                    elif i + 1 < len(bars):
                        pending = (i + 1, wanted, reason)
        if position:
            leave(stamps[-1], close[-1], "end_of_day")
        profit = sum(x["profit"] for x in trips[first_trip:])
        if abs(start_equity + profit - cash) > max(0.01, abs(cash) * 1e-9):
            raise IntradayError(f"accounting check failed on {day.date()}")
        equity[day] = cash
        if cash <= 0:
            status = "RUINED"
            break

    return IntradayResult(
        pd.Series(equity, dtype=float).rename_axis("date"),
        pd.DataFrame(trades, columns=_TRADE_COLUMNS),
        pd.DataFrame(trips, columns=_TRIP_COLUMNS), status)
