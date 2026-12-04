"""Intraday grid and engine: expected values are worked out by hand. No network, no LLM."""

import dataclasses

import numpy as np
import pandas as pd
import pytest

from quantforge.backtesting.checker import check_contract
from quantforge.backtesting.contract import StrategyContract, load_contract
from quantforge.backtesting.costs import CostModel
from quantforge.backtesting.intraday import (
    DataRules, IntradayError, RiskLevels, Sessions, Signals, build_grid, decision_times,
    make_signals, simulate_intraday, split_sessions,
)
from quantforge.backtesting.variants import default_risk_variant

FREE = CostModel(model="none")
ONE_PERCENT = CostModel(model="percent", params={"rate": 0.01})
RULES = DataRules("first_bar_close", "close", 2, "last_price")
CONTRACT = "backtest_contracts/beat_the_market_niftybees.json"
DAY = pd.Timestamp("2024-01-01")


def bars(day, rows):
    """rows: (clock, open, high, low, close, volume)"""
    index = pd.DatetimeIndex([day + pd.Timedelta(f"{r[0]}:00") for r in rows], name="time")
    return pd.DataFrame([r[1:] for r in rows], columns=["open", "high", "low", "close", "volume"],
                        index=index, dtype=float)


def flat(clock, price, volume=1):
    return (clock, price, price, price, price, volume)


# one day, two decisions (09:30 and 10:00); bars before each, then the close
def one_day(rows):
    return Sessions([DAY], [bars(DAY, rows)], [])


def signals(prices, *, long=(0, 0), short=(0, 0), out_long=(0, 0), out_short=(0, 0),
            leverage=1.0, **risk):
    row = lambda v: np.array([v], bool)
    return Signals(["09:30", "10:00"], np.array([prices], float), row(long), row(short),
                   row(out_long), row(out_short), np.array([leverage]), np.array([100.0]), **risk)


DAY_ROWS = [flat("09:15", 100), flat("09:29", 100), flat("09:30", 101), flat("09:59", 110),
            flat("10:00", 111), flat("15:29", 120)]


def run(rows=DAY_ROWS, mode="signal_close", costs=FREE, **kw):
    prices = kw.pop("prices", (100, 110))
    return simulate_intraday(one_day(rows), signals(prices, **kw), start=0, capital=1000.0,
                             costs=costs, fill_mode=mode)


def test_a_long_is_bought_at_the_decision_price_and_closed_at_the_end_of_day():
    result = run(long=(1, 0))
    assert list(result.trades.units) == [10, -10]          # floor(1000 x 1 / 100)
    assert list(result.trades.price) == [100, 120]
    assert result.equity.iloc[-1] == 1200
    assert list(result.trips.exit_reason) == ["end_of_day"]


def test_next_close_fills_at_the_minute_that_starts_at_the_decision():
    result = run(long=(1, 0), mode="next_close")
    assert list(result.trades.price) == [101, 120]
    assert result.trades.time.iloc[0] == DAY + pd.Timedelta("09:30:00")


def test_a_short_profits_when_the_price_falls_and_costs_are_paid_both_ways():
    rows = [flat("09:15", 100), flat("09:29", 100), flat("09:59", 90), flat("15:29", 80)]
    result = run(rows, short=(1, 0), costs=ONE_PERCENT, prices=(100, 90))
    assert result.trips.profit.iloc[0] == pytest.approx(200 - 10 - 8)
    assert result.equity.iloc[-1] == pytest.approx(1182)


def test_an_exit_with_the_opposite_entry_reverses_in_one_step():
    result = run(long=(1, 0), out_long=(0, 1), short=(0, 1))
    assert list(result.trips.side) == ["long", "short"]
    assert list(result.trades.price) == [100, 110, 110, 120]
    assert result.equity.iloc[-1] == 1000 + 100 - 100


def test_no_re_entry_in_the_same_direction_at_the_decision_that_closed():
    result = run(long=(1, 1), out_long=(0, 1))
    assert len(result.trips) == 1 and result.equity.iloc[-1] == 1100


RISK = RiskLevels(0.02, 0.025, False)      # weight 1: levels 98 and 97.5 for a long


def risk_run(rows, price_at_ten, side="long", **kw):
    key = {"long": {"long": (1, 0), "risk_long": RISK}, "short": {"short": (1, 0), "risk_short": RISK}}[side]
    return run(rows, prices=(100, price_at_ten), **key, **kw)


@pytest.mark.parametrize("price, reason", [(97.9, "capital_stop"), (98.0, "end_of_day")])
def test_the_close_level_acts_only_past_it(price, reason):
    rows = [flat("09:15", 100), flat("09:29", 100), flat("09:59", price), flat("15:29", 99)]
    assert list(risk_run(rows, price).trips.exit_reason) == [reason]


@pytest.mark.parametrize("bar, price, reason", [
    (("09:40", 99, 99, 97.5, 99, 1), 97.5, "emergency_stop"),
    (("09:40", 96, 96, 95, 96, 1), 96, "emergency_stop_gap"),
])
def test_touching_the_emergency_level_sells_at_once(bar, price, reason):
    rows = [flat("09:15", 100), flat("09:29", 100), bar, flat("15:29", 99)]
    result = risk_run(rows, 99)
    assert list(result.trips.exit_reason) == [reason] and result.trips.exit_price.iloc[0] == price


def test_the_emergency_level_is_mirrored_for_a_short():
    rows = [flat("09:15", 100), flat("09:29", 100), ("09:40", 101, 103, 101, 101, 1), flat("15:29", 99)]
    result = risk_run(rows, 101, side="short")
    assert result.trips.exit_price.iloc[0] == pytest.approx(102.5)


def test_no_sizing_means_no_trade():
    assert run(long=(1, 0), leverage=np.nan).trades.empty


def test_both_entries_true_is_an_error():
    with pytest.raises(IntradayError, match="both true"):
        run(long=(1, 0), short=(1, 0))


def test_short_days_are_skipped_and_hours_limited():
    frame = pd.concat([bars(DAY, [flat("09:00", 1), flat("09:15", 100), flat("09:16", 100), flat("15:30", 1)]),
                       bars(DAY + pd.Timedelta("1D"), [flat("18:15", 100)]),
                       bars(DAY + pd.Timedelta("2D"), [flat("09:15", 100)])]).reset_index()
    sessions = split_sessions(frame, "09:15", "15:30", RULES)
    assert sessions.days == [DAY] and len(sessions.bars[0]) == 2
    assert sessions.skipped == ["2024-01-03"]


def synthetic(days, seed=3):
    rng = np.random.default_rng(seed)
    minutes = pd.timedelta_range("09:15:00", "15:29:00", freq="1min")
    level, frames = 100.0, []
    for day in pd.bdate_range("2024-01-01", periods=days):
        close = level * np.cumprod(1 + rng.normal(0, 0.0008, len(minutes)))
        frames.append(pd.DataFrame({"time": day + minutes, "open": close, "high": close * 1.0004,
                                    "low": close * 0.9996, "close": close,
                                    "volume": rng.integers(1, 100, len(minutes)).astype(float)}))
        level = close[-1] * (1 + rng.normal(0, 0.005))
    return pd.concat(frames, ignore_index=True)


def test_grid_values_match_a_direct_calculation():
    contract = load_contract(__import__("pathlib").Path(CONTRACT))
    frame = synthetic(20)
    frame.loc[0, ["open", "high"]] = 500.0                 # a false opening print
    sessions = split_sessions(frame, "09:15", "15:30", RULES)
    grid = build_grid(contract, sessions, RULES)
    assert decision_times(contract)[:3] == ["09:30", "10:00", "10:30"] and decision_times(contract)[-1] == "15:00"
    value = lambda name, day, clock: grid.series[name].loc[sessions.days[day] + pd.Timedelta(f"{clock}:00"), "niftybees"]
    first = sessions.bars[0]
    assert value("day_open", 0, "10:00") == first.close.iloc[0]
    before = first[first.index < sessions.days[0] + pd.Timedelta("10:00:00")]
    typical = ((before.high + before.low + before.close) / 3).to_numpy(float, copy=True)
    typical[0] = before.close.iloc[0]
    assert value("vwap", 0, "10:00") == pytest.approx((typical * before.volume).sum() / before.volume.sum())
    moves = [abs(b.close.loc[d + pd.Timedelta("09:59:00")] / b.close.iloc[0] - 1)
             for d, b in zip(sessions.days[1:15], sessions.bars[1:15])]
    assert value("average_move", 15, "10:00") == pytest.approx(np.mean(moves))
    opened, previous = sessions.bars[15].close.iloc[0], sessions.bars[14].close.iloc[-1]
    assert value("upper", 15, "10:00") == pytest.approx(max(opened, previous) * (1 + np.mean(moves)))
    assert value("lower", 15, "10:00") == pytest.approx(min(opened, previous) * (1 - np.mean(moves)))
    closes = np.array([b.close.iloc[-1] for b in sessions.bars])
    returns = closes[1:15] / closes[0:14] - 1
    assert value("daily_volatility", 15, "10:00") == pytest.approx(returns.std(ddof=1))
    assert np.isnan(value("average_move", 13, "10:00")) and np.isnan(value("daily_volatility", 14, "10:00"))


@pytest.mark.parametrize("mode", ["signal_close", "next_close"])
def test_the_real_contract_trades_both_ways_and_never_sees_the_future(mode):
    contract = default_risk_variant(load_contract(__import__("pathlib").Path(CONTRACT))
                                    .model_copy(update={"variant": "base"}), 2.0, 2.5)
    frame = synthetic(80)
    cut = frame.time.dt.normalize().unique()[50] + pd.Timedelta("11:00:00")
    later = frame.copy()
    later.loc[later.time >= cut, ["open", "high", "low", "close"]] *= 1.3

    def go(data):
        sessions = split_sessions(data, "09:15", "15:30", RULES)
        grid = build_grid(contract, sessions, RULES)
        made = make_signals(contract, grid, len(sessions.days), None)
        return simulate_intraday(sessions, made, start=20, capital=1e6, costs=ONE_PERCENT, fill_mode=mode)

    first, second = go(frame), go(later)
    assert {"long", "short"} <= set(first.trips.side) and len(first.trips) > 20
    early = lambda r: r.trades[r.trades.time < cut].reset_index(drop=True)
    pd.testing.assert_frame_equal(early(first), early(second))
    assert (first.trips.entry_time.dt.date == first.trips.exit_time.dt.date).all()


def test_leverage_follows_the_contract_cap_or_the_comparison_cap():
    contract = load_contract(__import__("pathlib").Path(CONTRACT))
    sessions = split_sessions(synthetic(20), "09:15", "15:30", RULES)
    grid = build_grid(contract, sessions, RULES)
    full = make_signals(contract, grid, 20, None).leverage[15:]
    assert (full <= 4).all() and (make_signals(contract, grid, 20, 1.0).leverage[15:] <= 1).all()


def test_the_default_stop_covers_both_sides_of_an_intraday_contract():
    base = load_contract(__import__("pathlib").Path(CONTRACT)).model_copy(update={"variant": "base"})
    assert [s.side for s in default_risk_variant(base, 2.0, 2.5).stops] == ["long", "short"]


def test_a_session_belongs_to_one_minute_contracts_only():
    data = load_contract(__import__("pathlib").Path(CONTRACT)).model_dump(mode="json", exclude_none=True)
    with pytest.raises(ValueError, match="session"):
        StrategyContract.model_validate({**data, "bar": "1d"})
