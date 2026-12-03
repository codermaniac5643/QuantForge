"""Engine core: every expected figure below is worked out by hand."""

import json

import numpy as np
import pandas as pd
import pytest

from quantforge.backtesting.capabilities import compute_indicator, evaluate
from quantforge.backtesting.contract import Condition, Costs
from quantforge.backtesting.costs import CostModel, cost_model_from_contract, load_cost_profile
from quantforge.backtesting.engine import EngineError, Market, Order, check_books, simulate

FREE = CostModel(model="none")
ONE_PERCENT = CostModel(model="percent", params={"rate": 0.01})
nan = np.nan


def frame(values, columns=("a",)):
    rows = np.array(values, dtype=float).reshape(len(values), len(columns))
    return pd.DataFrame(rows, columns=list(columns),
                        index=pd.date_range("2020-01-01", periods=len(rows), name="date"))


def script(orders):
    """decide() that returns the listed weights on the listed bars."""
    return lambda view: Order(np.array(orders[view.bar], float)) if view.bar in orders else None


def run(market, orders, mode="signal_close", costs=FREE, capital=1000.0, held="hold"):
    return simulate(market, script(orders), fill_mode=mode, costs=costs,
                    starting_capital=capital, held_without_price=held)


def test_signal_close_buys_and_sells_at_the_same_close():
    result = run(Market(frame([100, 110, 121, 100])), {0: [1.0], 2: [0.0]})
    assert list(result.equity) == pytest.approx([1000, 1100, 1210, 1210])
    assert list(result.trades.price) == [100, 121]
    assert list(result.trades.units) == pytest.approx([10, -10])
    assert result.open_positions.empty


def test_next_close_and_next_open_fill_one_bar_later():
    close = frame([100, 110, 121, 100])
    later = run(Market(close), {0: [1.0], 2: [0.0]}, mode="next_close")
    assert list(later.trades.price) == [110, 100]
    assert later.equity.iloc[-1] == pytest.approx(1000 / 110 * 100)

    opens = frame([99, 125, 120, 90])   # gaps both ways are taken as they come
    at_open = run(Market(close, open=opens), {0: [1.0], 2: [0.0]}, mode="next_open")
    assert list(at_open.trades.price) == [125, 90]
    assert list(at_open.trades.decided) == [close.index[0], close.index[2]]
    assert list(at_open.equity) == pytest.approx([1000, 880, 968, 720])


def test_percent_costs_are_paid_and_buys_shrink_to_fit_cash():
    result = run(Market(frame([100, 110, 110])), {0: [1.0], 1: [0.0]}, costs=ONE_PERCENT)
    bought = 1000 / 1.01 / 100
    assert result.trades.units.iloc[0] == pytest.approx(bought)
    assert result.cash.iloc[0] == pytest.approx(0, abs=1e-6)
    assert result.equity.iloc[1] == pytest.approx(bought * 110 * 0.99)
    assert "reduced_to_fit_cash" in set(result.events.event)


def test_borrowing_pays_costs_and_interest_instead_of_shrinking():
    close = frame([100, 100])
    rate = pd.Series([0.0, 0.001], index=close.index)
    result = run(Market(close, lend_rate=rate, borrow_rate=rate * 2), {0: [2.0]}, costs=ONE_PERCENT)
    assert result.cash.iloc[0] == pytest.approx(-1020)           # 2000 bought, 20 cost
    assert result.interest.iloc[1] == pytest.approx(-2.04)
    assert result.equity.iloc[1] == pytest.approx(980 - 2.04)


def test_idle_cash_earns_the_rate_of_each_bar_and_a_missing_rate_stops_the_run():
    close = frame([100, 100, 100])
    rate = pd.Series([0.5, 0.01, 0.02], index=close.index)       # nothing accrues on the first bar
    result = run(Market(close, lend_rate=rate), {})
    assert result.equity.iloc[-1] == pytest.approx(1000 * 1.01 * 1.02)
    with pytest.raises(EngineError, match="no interest rate"):
        run(Market(close, lend_rate=rate.iloc[:2]), {})


def test_per_share_costs_with_minimum_and_sell_multiplier():
    model = CostModel(model="per_share", params={"per_share": 0.01, "minimum": 1.0, "sell_multiplier": 2.0})
    charged = model.charge(np.array([50.0, 500.0, -500.0, 0.0]), np.array([10.0, 10.0, 10.0, nan]))
    assert list(charged) == [1.0, 5.0, 10.0, 0.0]


def test_cost_profiles_need_every_parameter_and_a_source(tmp_path):
    config = tmp_path / "backtest.json"
    good = {"model": "percent", "params": {"rate": 0.001}, "source": "broker schedule, 2026"}
    config.write_text(json.dumps({"cost_profiles": {"mine": good, "bare": {"model": "percent", "params": {"rate": 0.001}}}}))
    assert load_cost_profile(config, "mine").params["rate"] == 0.001
    with pytest.raises(ValueError):
        load_cost_profile(config, "bare")
    with pytest.raises(ValueError, match="no cost profile"):
        load_cost_profile(config, "other")
    with pytest.raises(ValueError):
        CostModel(model="percent", params={})
    paper = cost_model_from_contract(Costs(model="percent", params={"rate": {"percent": 0.1}}, sources=["spec:c"]))
    assert paper.params["rate"] == pytest.approx(0.001)


def test_order_for_an_asset_without_a_price_is_rejected_not_carried():
    close = frame([[100, nan], [100, 50], [100, 50]], columns=("a", "b"))
    result = run(Market(close), {0: [0.5, 0.5]})
    assert list(result.trades.asset) == ["a"]
    assert list(result.events.event) == ["rejected_no_price"]
    assert result.units["b"].eq(0).all()


@pytest.mark.parametrize("held, final, sales", [("hold", 1200, 0), ("close_at_last_price", 1100, 1)])
def test_a_held_asset_that_loses_its_price(held, final, sales):
    result = run(Market(frame([100, 110, nan, 120])), {0: [1.0]}, held=held)
    assert result.equity.iloc[2] == pytest.approx(1100)
    assert result.equity.iloc[3] == pytest.approx(final)
    assert (result.trades.reason == "price_missing").sum() == sales
    assert ("held_without_price" in set(result.events.event)) == (held == "hold")


@pytest.mark.parametrize("mode", ["signal_close", "next_close"])
def test_nothing_is_ordered_on_the_last_bar_and_open_positions_are_listed(mode):
    result = run(Market(frame([100, 100, 130])), {0: [1.0], 2: [0.0]}, mode=mode)
    assert len(result.trades) == 1
    assert list(result.events.event) == ["rejected_end_of_data"]
    assert result.open_positions.value.iloc[0] == pytest.approx(1300)


def test_untouched_positions_drift_and_rebalanced_ones_are_traded_back():
    close = frame([[100, 100], [200, 100], [200, 100]], columns=("a", "b"))
    drift = run(Market(close), {0: [0.5, 0.5], 1: [nan, nan]})
    assert len(drift.trades) == 2
    assert drift.weights["a"].iloc[1] == pytest.approx(2 / 3)
    back = run(Market(close), {0: [0.5, 0.5], 1: [0.5, 0.5]})
    assert back.weights.iloc[1].tolist() == pytest.approx([0.5, 0.5])
    assert back.equity.iloc[1] == pytest.approx(1500)


def test_unaffordable_orders_without_borrowing_stop_the_run():
    close = frame([[100, 100], [200, 100], [200, 100]], columns=("a", "b"))
    with pytest.raises(EngineError, match="priority rule"):
        run(Market(close), {0: [0.5, 0.0], 1: [nan, 0.5]})


def test_leverage_can_ruin_the_account_and_the_run_stops():
    close = frame([100, 40, 80])
    free_loan = pd.Series(0.0, index=close.index)
    result = run(Market(close, borrow_rate=free_loan), {0: [2.0]})
    assert result.status == "RUINED"
    assert len(result.equity) == 2 and result.equity.iloc[-1] == pytest.approx(-200)


def test_equity_gone_at_the_open_ruins_the_run_even_if_the_close_recovers():
    close = frame([100, 100, 100, 100])
    opens = frame([100, 100, 40, 100])
    loan = pd.Series(0.0, index=close.index)
    result = run(Market(close, open=opens, borrow_rate=loan), {0: [2.0], 1: [2.0]}, mode="next_open")
    assert result.status == "RUINED" and len(result.equity) == 3


@pytest.mark.parametrize("market, orders, mode, message", [
    (Market(frame([100, 0])), {}, "signal_close", "positive"),
    (Market(frame([100, 100]).iloc[::-1]), {}, "signal_close", "in order"),
    (Market(frame([100, 100])), {}, "next_open", "open prices"),
    (Market(frame([100, 100])), {0: [-0.5]}, "signal_close", "short"),
    (Market(frame([100, 100])), {0: [0.5, 0.5]}, "signal_close", "per asset"),
])
def test_bad_inputs_are_refused(market, orders, mode, message):
    with pytest.raises(EngineError, match=message):
        run(market, orders, mode=mode)


def test_books_must_agree_to_the_cent():
    check_books(1000.004, 1000.0, "d")
    with pytest.raises(EngineError, match="accounting"):
        check_books(1000.02, 1000.0, "d")
    with pytest.raises(EngineError, match="accounting"):
        check_books(nan, 1000.0, "d")


def random_market(seed, bars=300, assets=4):
    rng = np.random.default_rng(seed)
    values = 100 * np.cumprod(1 + rng.normal(0, 0.02, (bars, assets)), axis=0)
    values[rng.random((bars, assets)) < 0.03] = nan
    return frame(values, columns=tuple("abcd"[:assets]))


def above_average(close):
    average = compute_indicator("sma", [close], {"period": 10}, {}, "skip")
    held, _ = evaluate(Condition(op="gt", args=["close", "sma"]), {"close": close, "sma": average}, "skip")
    wanted = held.to_numpy()
    return lambda view: Order(np.where(wanted[view.bar], 0.25, 0.0))


@pytest.mark.parametrize("mode", ["signal_close", "next_open", "next_close"])
@pytest.mark.parametrize("held", ["hold", "close_at_last_price"])
def test_books_hold_on_messy_data_and_the_future_changes_nothing(mode, held):
    close = random_market(7)
    spiked = close.copy()
    cut = 200
    spiked.iloc[cut:] *= 25                           # a future the past must not see
    rate = pd.Series(0.0001, index=close.index)

    def go(prices):
        # a loan rate, so drifted positions that block cash cannot stop the run
        market = Market(prices, open=prices * 1.001, lend_rate=rate, borrow_rate=rate)
        return simulate(market, above_average(prices), fill_mode=mode, costs=ONE_PERCENT,
                        starting_capital=1e6, held_without_price=held)

    first, second = go(close), go(spiked)
    pd.testing.assert_series_equal(first.equity.iloc[:cut], second.equity.iloc[:cut])
    before = lambda t: t[t.date < close.index[cut]].reset_index(drop=True)
    pd.testing.assert_frame_equal(before(first.trades), before(second.trades))
    assert not first.equity.iloc[cut:].equals(second.equity.iloc[cut:])
    again = go(close)
    pd.testing.assert_frame_equal(first.trades, again.trades)
