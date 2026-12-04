"""Contract to orders (Milestone 23). Expected trades are worked out by hand."""

import uuid
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from pydantic import ValidationError

from quantforge.backtesting.checker import check_contract, open_ties, spec_hash
from quantforge.backtesting.contract import StrategyContract, load_contract
from quantforge.backtesting.costs import CostModel
from quantforge.backtesting.engine import Market, simulate
from quantforge.backtesting.strategy import ContractStrategy, StrategyError
from quantforge.backtesting.variants import default_risk_variant

FREE = CostModel(model="none")
ONE_PERCENT = CostModel(model="percent", params={"rate": 0.01})
nan = np.nan
S = ["spec:r"]


def contract(*, trailing=False, risk=None, exit_rule=True, entry=None, indicators=None,
             sizing=None, limits=(), ties=None, assets=("a",), schedule=("every_bar", "every_bar"),
             bar="1d", available=False):
    """A small contract. By default: buy above 100 ("floor"), sell below it."""
    indicators = indicators or {"floor": {"kind": "highest", "inputs": ["anchor"], "params": {"period": 1}}}
    stops = []
    if trailing:
        stops.append({"kind": "trailing", "side": "long", "level": "trail", "ratchet": "favourable_only",
                      "initial": "level_on_entry_bar", "check_against": "previous_bar_stop", "sources": S})
        indicators["trail"] = {"kind": "lowest", "inputs": ["close"], "params": {"period": 3}}
    if risk is not None:
        stops.append({"kind": "capital_at_risk", "risk": {"percent": risk}, "sources": S})
    side = {"entry": {"when": entry or {"op": "gt", "args": ["close", "floor"]}, "sources": S}}
    if exit_rule:
        side["exit"] = {"when": {"op": "lt", "args": ["close", "floor"]}, "sources": S}
    ties = {"entry_exit_equality": "keep_current_state", "stop_equality": "stay_in_position",
            "risk_stop_equality": "stay_in_position"} | (ties or {})
    return StrategyContract.model_validate({
        "contract_schema": 1, "contract_id": "t", "contract_version": 1, "title": "t",
        "strategy_id": str(uuid.uuid4()), "paper_id": str(uuid.uuid4()), "spec_version": 1,
        "spec_sha256": "0" * 64, "bar": bar,
        "universe": {"assets": list(assets), "weights_use_available_assets": available, "sources": S},
        "data": {"fields": ["close", "anchor"] if "anchor" in str(indicators) else ["close"],
                 "adjustment": "total_return", "sources": S},
        "indicators": {k: {**v, "sources": S} for k, v in indicators.items()},
        "long": side, "stops": stops,
        "fill": {"mode": "signal_close", "sources": S},
        "schedule": {"evaluate": schedule[0], "rebalance": schedule[1], "sources": S},
        "sizing": sizing or {"kind": "fixed_weight", "params": {"weight": {"percent": 20}}, "sources": S},
        "limits": list(limits), "cash": {"sources": S}, "costs": {"model": "none", "sources": S},
        "ties": [{"case": k, "rule": v, "sources": S} for k, v in ties.items()],
    })


def frame(values, assets=("a",), freq="D", start="2020-01-01"):
    rows = np.array(values, dtype=float).reshape(len(values), len(assets))
    return pd.DataFrame(rows, columns=list(assets),
                        index=pd.date_range(start, periods=len(rows), freq=freq, name="date"))


def run(c, close, *, mode="signal_close", stop_start=None, costs=FREE, opens=None, borrow=False,
        frequency="1d", trading=None, missing="skip"):
    trading = close if trading is None else trading
    fields = {"close": close}
    if "anchor" in c.data.fields:
        fields["anchor"] = pd.DataFrame(100.0, index=close.index, columns=close.columns)
    strategy = ContractStrategy(c, fields, frequency=frequency, trading_dates=trading.index,
                                assets=list(close.columns), fill_mode=mode, missing_bars=missing,
                                stop_start=stop_start)
    free_loan = pd.Series(0.0, index=trading.index) if borrow else None
    result = simulate(Market(trading, open=opens, borrow_rate=free_loan), strategy, fill_mode=mode,
                      costs=costs, starting_capital=1000.0, held_without_price="hold")
    return result, strategy


def moves(result):
    """(bar number, bought or sold, reason) for every trade."""
    days = list(result.equity.index)
    return [(days.index(t.date), "buy" if t.units > 0 else "sell", t.reason)
            for t in result.trades.itertuples() if t.reason != "rebalance"]


@pytest.mark.parametrize("tie, expected", [
    ("keep_current_state", [(1, "buy", "entry"), (3, "sell", "exit_rule")]),
    ("enter", [(0, "buy", "entry"), (3, "sell", "exit_rule")]),
    ("exit", [(1, "buy", "entry"), (2, "sell", "exit_rule")]),
])
def test_exact_tie_follows_the_users_answer(tie, expected):
    result, _ = run(contract(ties={"entry_exit_equality": tie}), frame([100, 110, 100, 90, 90]))
    assert moves(result) == expected


def test_trailing_stop_ratchets_and_is_checked_against_the_previous_level():
    # buy above 100; trail = lowest close of 3 bars
    c = contract(trailing=True, exit_rule=False)
    #        0   1   2    3    4    5    6    7    8
    close = [90, 95, 110, 120, 130, 112, 105, 115, 115]
    result, strategy = run(c, frame(close))
    # bought on bar 2 with stop 90; it rises to 95, 110, then 112; 105 < 112 sells
    assert moves(result) == [(2, "buy", "entry"), (6, "sell", "trailing_stop"), (7, "buy", "entry")]


@pytest.mark.parametrize("tie, sold_on", [("stay_in_position", 5), ("exit", 4)])
def test_close_exactly_on_the_trailing_stop(tie, sold_on):
    c = contract(trailing=True, exit_rule=False, ties={"stop_equality": tie})
    result, _ = run(c, frame([90, 95, 110, 120, 95, 94, 94]))
    assert moves(result)[1] == (sold_on, "sell", "trailing_stop")


def test_no_purchase_while_the_stop_level_is_unknown():
    result, _ = run(contract(trailing=True, exit_rule=False), frame([110, 111, 112, 113]))
    assert moves(result)[0][0] == 2


@pytest.mark.parametrize("stop_start, sold", [("signal_bar", True), ("fill_bar", False)])
def test_with_a_delayed_fill_the_user_says_where_the_stop_starts(stop_start, sold):
    c = contract(trailing=True, exit_rule=False)
    close = frame([101, 99, 110, 98, 105, 105])   # signal bar 2 (stop 99), fill bar 3 closes at 98
    result, _ = run(c, close, mode="next_close", stop_start=stop_start)
    assert moves(result)[0] == (3, "buy", "entry")
    assert ((4, "sell", "trailing_stop") in moves(result)) is sold


def test_delayed_fill_without_that_choice_is_refused():
    with pytest.raises(StrategyError, match="stop_start"):
        run(contract(trailing=True, exit_rule=False), frame([101, 99, 110]), mode="next_close")


def test_gap_through_a_stop_fills_at_the_next_open():
    c = contract(trailing=True, exit_rule=False)
    close = frame([90, 95, 110, 105, 80, 80, 80])     # stop 95; bar 4 closes under it
    opens = frame([90, 95, 108, 100, 100, 60, 80])    # and bar 5 opens far below
    result, _ = run(c, close, mode="next_open", opens=opens, stop_start="fill_bar")
    sale = result.trades[result.trades.reason == "trailing_stop"].iloc[0]
    assert (sale.date, sale.price) == (close.index[5], 60)


@pytest.mark.parametrize("tie, sold_on", [("stay_in_position", 3), ("exit", 2)])
def test_risk_stop_sits_below_the_price_paid_and_does_not_move(tie, sold_on):
    # 20% position, 2% of capital at risk: stop 10% below the 200 paid
    c = contract(risk=2, ties={"risk_stop_equality": tie})
    result, _ = run(c, frame([200, 260, 180, 179, 90, 90]))
    assert moves(result)[:2] == [(0, "buy", "entry"), (sold_on, "sell", "risk_stop")]
    assert result.trades.reason.eq("rebalance").any()     # resizing did not reset the stop


def test_risk_stop_uses_the_weight_actually_bought():
    c = contract(risk=2, sizing={"kind": "fixed_weight", "params": {"weight": {"percent": 100}}, "sources": S})
    result, _ = run(c, frame([200, 197, 195.9, 195.9]), costs=ONE_PERCENT)
    # costs shrink the purchase to 1/1.01 of equity: stop = 200 x (1 - 0.02 x 1.01) = 195.96
    assert moves(result)[1] == (2, "sell", "risk_stop")


def test_position_no_larger_than_the_risk_needs_no_stop():
    c = contract(risk=2, sizing={"kind": "fixed_weight", "params": {"weight": {"percent": 2}}, "sources": S})
    result, _ = run(c, frame([200, 101, 101, 101]))
    assert [m[1] for m in moves(result)] == ["buy"]


@pytest.mark.parametrize("risk, reason", [(2, "trailing_stop"), (0.2, "risk_stop")])
def test_the_higher_of_two_stops_is_named(risk, reason):
    c = contract(trailing=True, risk=risk, exit_rule=False)
    # paid 200; trail = 190; risk stop 180 (2%) or 198 (0.2%)
    result, _ = run(c, frame([190, 195, 200, 100, 100]))
    assert moves(result)[1] == (3, "sell", reason)


def volatility_contract(**changes):
    indicators = {
        "floor": {"kind": "highest", "inputs": ["anchor"], "params": {"period": 1}},
        "daily": {"kind": "pct_change", "inputs": ["close"], "params": {}},
        "vol": {"kind": "stdev", "inputs": ["daily"], "params": {"period": 2}},
    }
    c = contract(indicators=indicators, assets=("a", "b"), sizing={
        "kind": "inverse_volatility", "volatility": "vol", "params": {"target": {"percent": 3}},
        "sources": S}, limits=[{"kind": "max_gross_exposure", "method": "scale_all",
                                "params": {"cap": {"percent": 200}}, "sources": S}], **changes)
    data = c.model_dump(mode="json", exclude_none=True)
    data["conventions"] = [{"case": "volatility_divisor", "rule": "population", "sources": S}]
    return StrategyContract.model_validate(data)


def test_inverse_volatility_weights_and_the_exposure_cap():
    # a swings +-1% (vol 0.01), b +-4% (vol 0.04): weights 1.5% / vol = 1.5 and 0.375
    a = [200, 202, 199.98, 199.98]        # nothing is ordered on the last bar
    b = [200, 208, 199.68, 199.68]
    result, strategy = run(volatility_contract(), frame(np.column_stack([a, b]), ("a", "b")), borrow=True)
    assert result.weights.iloc[2].tolist() == pytest.approx([1.5, 0.375])
    quiet = [200, 201, 199.995, 199.995]          # vol 0.005: weight 3.0, total 3.375 is cut to 2.0
    result, strategy = run(volatility_contract(), frame(np.column_stack([quiet, b]), ("a", "b")), borrow=True)
    assert result.weights.iloc[2].tolist() == pytest.approx([3.0 * 2 / 3.375, 0.375 * 2 / 3.375])
    bar2 = strategy.exposure.iloc[0]
    assert (bar2.gross_wanted, bar2.gross_ordered) == (pytest.approx(3.375), pytest.approx(2.0))


def test_assets_without_data_do_not_count_and_zero_volatility_buys_nothing():
    a = [200, 202, 199.98, 199.98]
    only_a = frame(np.column_stack([a, [nan] * 4]), ("a", "b"))
    result, _ = run(volatility_contract(available=True), only_a, borrow=True)
    assert result.weights["a"].iloc[2] == pytest.approx(2.0)       # 3% / 0.01 = 3, capped
    flat = frame(np.column_stack([a, [200] * 4]), ("a", "b"))
    result, _ = run(volatility_contract(), flat, borrow=True)
    assert result.units["b"].eq(0).all()


def test_monthly_rules_on_daily_prices_decide_at_month_end_and_fill_the_next_day():
    days = pd.bdate_range("2020-01-01", "2020-04-15", name="date")
    close = pd.DataFrame({"a": 90.0}, index=days)
    close.loc["2020-01-15":, "a"] = 110.0          # above 100 from mid January
    close.loc["2020-03-05":, "a"] = 80.0
    result, _ = run(contract(bar="1mo", schedule=("month_end", "month_end")), close, mode="next_close")
    # the fall on 5 March is acted on only at the end of March
    assert [str(d.date()) for d in result.trades.date] == ["2020-02-03", "2020-04-01"]
    assert [str(d.date()) for d in result.trades.decided] == ["2020-01-31", "2020-03-31"]


def test_a_rejected_purchase_is_not_assumed_and_needs_a_new_signal():
    close = frame([110, nan, 95, 95])            # signal on 0, no price on the fill day, signal gone
    result, _ = run(contract(), close, mode="next_close")
    assert result.trades.empty
    assert list(result.events.event) == ["rejected_no_price"]


def test_open_questions_and_unsupported_shapes_are_refused():
    unanswered = contract().model_copy(update={"ties": []})
    with pytest.raises(StrategyError, match="open questions"):
        run(unanswered, frame([110, 120]))
    with pytest.raises(StrategyError, match="more often"):
        run(contract(schedule=("month_end", "every_bar")), frame([110, 120]))
    with pytest.raises(StrategyError, match="data is"):
        run(contract(), frame([110, 120]), frequency="1mo")
    both = contract(entry={"op": "lt", "args": ["close", "floor"]}, ties={})
    with pytest.raises(StrategyError, match="both true"):
        run(both, frame([90, 90]))


@pytest.mark.parametrize("name", ["monthly_average", "century_industry_trends"])
@pytest.mark.parametrize("mode", ["signal_close", "next_close"])
def test_real_contracts_run_and_never_see_the_future(name, mode):
    folder = "tests/backtesting/fixtures" if name == "monthly_average" else "backtest_contracts"
    c = load_contract(Path(folder) / f"{name}.json")
    assets = c.universe.assets or ["x", "y", "z"]
    rng = np.random.default_rng(11)
    values = 100 * np.cumprod(1 + rng.normal(0.0005, 0.03, (240, len(assets))), axis=0)
    close = frame(values, tuple(assets), freq="ME" if c.bar == "1mo" else "D")
    later = close.copy()
    later.iloc[180:] *= 3
    start = "stop_start" if c.stops else None

    def go(prices):
        return run(c, prices, mode=mode, frequency=c.bar, borrow=bool(c.cash.borrow_pays),
                   costs=ONE_PERCENT, stop_start=start and "signal_bar")[0]

    first, second = go(close), go(later)
    assert len(first.trades) > 10
    pd.testing.assert_series_equal(first.equity.iloc[:180], second.equity.iloc[:180])


# --- the default risk variant -------------------------------------------------

def spec_and_base(tmp_path, extra=None):
    rule = lambda rid, text: {"rule_id": rid, "description": text}
    pillars = {"entry_signal": {"rules": [rule("r", "Buy above the 1-day level of 100; 20% each.")]}}
    pillars |= extra or {}
    c = contract(ties={})
    data = c.model_dump(mode="json", exclude_none=True)
    data["indicators"]["floor"]["params"] = {"period": 1}
    spec = {"strategy_id": data["strategy_id"], "paper_id": data["paper_id"], "version": 1,
            "variant": "base", "pillars": pillars}
    data["spec_sha256"] = spec_hash(spec)
    data["ties"] = []
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "strategy.json").write_text(
        '{"defaults": {"risk_per_trade_pct": 2.0, "risk_per_trade_touch_pct": 2.5}}')
    return spec, StrategyContract.model_validate(data)


def test_default_risk_variant_uses_the_configured_figure_and_asks_its_own_tie(tmp_path):
    spec, base = spec_and_base(tmp_path)
    variant = default_risk_variant(base, 2.0)
    assert "risk_stop_equality" in open_ties(variant) and "risk_stop_equality" not in open_ties(base)
    assert check_contract(variant, spec, "approved", tmp_path).errors == []
    both = default_risk_variant(base, 2.0, 2.5)
    assert check_contract(both, spec, "approved", tmp_path).errors == []
    assert check_contract(default_risk_variant(base, 2.0, 3.0), spec, "approved", tmp_path).errors
    wrong = default_risk_variant(base, 3.0)
    assert any("configured" in e for e in check_contract(wrong, spec, "approved", tmp_path).errors)
    claimed = variant.model_copy(update={"variant": "base"})
    assert any("quantforge_added" in e for e in check_contract(claimed, spec, "approved", tmp_path).errors)


@pytest.mark.parametrize("extra", [
    {"risk_management": {"rules": [{"rule_id": "rm", "description": "Risk 1% per trade."}]}},
    {"exit": {"rules": [{"rule_id": "x", "description": "Stop loss 8% below the entry price."}]}},
])
def test_no_default_risk_where_the_paper_protects_capital_itself(tmp_path, extra):
    spec, base = spec_and_base(tmp_path, extra)
    errors = check_contract(default_risk_variant(base, 2.0), spec, "approved", tmp_path).errors
    assert any("risk management of its own" in e for e in errors)


def test_risk_must_be_a_share_of_capital():
    with pytest.raises(ValidationError, match="risk must be"):
        contract(risk=0)


# --- the emergency level that sells on touch ----------------------------------

def touch_contract():
    data = contract(risk=2).model_dump(mode="json", exclude_none=True)
    data["stops"][0]["touch_risk"] = {"percent": 2.5}
    return StrategyContract.model_validate(data)


def day_run(days, mode="signal_close"):
    """days: (open, low, close). A 20% position bought at 100 has stops at 90 and 87.5."""
    c = touch_contract()
    prices = {name: frame([d[i] for d in days]) for i, name in enumerate(("open", "low", "close"))}
    strategy = ContractStrategy(
        c, {"close": prices["close"], "anchor": prices["close"] * 0 + 1}, frequency="1d",
        trading_dates=prices["close"].index, assets=["a"], fill_mode=mode, missing_bars="skip")
    return simulate(Market(prices["close"], open=prices["open"], low=prices["low"]), strategy,
                    fill_mode=mode, costs=FREE, starting_capital=1000.0, held_without_price="hold",
                    resting_stop=strategy.resting_stop)


BUY = (100, 100, 100)
AFTER = (100, 100, 100)


@pytest.mark.parametrize("day, sale", [
    ((95, 88, 91), None),                                  # inside the range, closes above 90
    ((95, 90, 90), None),                                  # closes exactly on 90
    ((95, 88, 89), (89, "risk_stop")),                     # closes below 90
    ((95, 87.5, 99), (87.5, "emergency_stop")),            # touches 87.5 and recovers
    ((95, 80, 99), (87.5, "emergency_stop")),              # falls through: out at the level
    ((87.5, 87, 99), (87.5, "emergency_stop_gap")),        # opens on the level
    ((82, 80, 99), (82, "emergency_stop_gap")),            # opens far below
])
def test_close_stop_and_emergency_stop(day, sale):
    result = day_run([BUY, day, AFTER])
    sold = result.trades[result.trades.units < 0]
    if sale is None:
        assert sold.empty
    else:
        assert (sold.price.iloc[0], sold.reason.iloc[0]) == (pytest.approx(sale[0]), sale[1])


def test_no_new_purchase_on_the_bar_that_stopped_it_out():
    result = day_run([BUY, (95, 80, 120), (120, 120, 120), (120, 120, 120)])
    days = list(result.equity.index)
    assert [(days.index(t.date), t.reason) for t in result.trades.itertuples() if t.reason != "rebalance"] == [
        (0, "entry"), (1, "emergency_stop"), (2, "entry")]
    assert result.equity.iloc[1] == pytest.approx(1000 - 2 * 12.5)   # 2.5% of capital lost


def test_bought_at_the_open_can_be_stopped_the_same_day_and_a_stop_cancels_the_days_order():
    at_open = day_run([BUY, (100, 80, 99), AFTER, AFTER], mode="next_open")
    assert list(at_open.trades.reason[:2]) == ["entry", "emergency_stop"]
    assert at_open.trades.date.iloc[0] == at_open.trades.date.iloc[1]
    at_close = day_run([BUY, BUY, (95, 80, 120), AFTER, AFTER], mode="next_close")
    assert "cancelled_by_stop" in set(at_close.events.event)
    day = at_close.equity.index[2]
    assert list(at_close.trades[at_close.trades.date == day].reason) == ["emergency_stop"]


def test_a_touch_stop_needs_open_and_low_prices():
    with pytest.raises(Exception, match="open and low"):
        c = touch_contract()
        close = frame([100, 100])
        strategy = ContractStrategy(c, {"close": close, "anchor": close * 0 + 99}, frequency="1d",
                                    trading_dates=close.index, assets=["a"], fill_mode="signal_close",
                                    missing_bars="skip")
        simulate(Market(close), strategy, fill_mode="signal_close", costs=FREE, starting_capital=1.0,
                 held_without_price="hold", resting_stop=strategy.resting_stop)
    with pytest.raises(ValidationError, match="touch_risk"):
        data = touch_contract().model_dump(mode="json", exclude_none=True)
        data["stops"][0]["touch_risk"] = {"percent": 1}
        StrategyContract.model_validate(data)
