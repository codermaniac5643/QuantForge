"""Capabilities (Milestone 21) against hand-calculated values."""

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from quantforge.backtesting.capabilities import (
    cap_gross_exposure, compute_indicator, compute_indicators, evaluate, fixed_weight,
    inverse_volatility, next_stop, stop_hit,
)
from quantforge.backtesting.catalogue import INDICATORS
from quantforge.backtesting.checker import _check_wiring, CheckReport, open_conventions
from quantforge.backtesting.contract import Condition, Convention, load_contract

REPO = Path(__file__).resolve().parents[2]
NAN = np.nan
CONVENTIONS = {"ema_start": "average_of_first_period", "volatility_divisor": "sample"}


def frame(*values, name="a"):
    return pd.DataFrame({name: np.array(values, dtype=float)},
                        index=pd.date_range("2020-01-01", periods=len(values), name="date"))


def values(result):
    return result.iloc[:, 0].tolist()


def run(kind, inputs, missing="skip", conventions=CONVENTIONS, **params):
    return values(compute_indicator(kind, inputs, params, conventions, missing))


def same(actual, expected):
    np.testing.assert_allclose(np.array(actual, float), np.array(expected, float), equal_nan=True)


PRICES = frame(10, 12, 11, 15)


@pytest.mark.parametrize("kind,params,expected", [
    ("sma", {"period": 3}, [NAN, NAN, 11, 38 / 3]),
    ("highest", {"period": 3}, [NAN, NAN, 12, 15]),
    ("lowest", {"period": 3}, [NAN, NAN, 10, 11]),
    ("pct_change", {}, [NAN, 0.2, -1 / 12, 4 / 11]),
    ("mean_abs_change", {"period": 2}, [NAN, NAN, 1.5, 2.5]),
    ("stdev", {"period": 3}, [NAN, NAN, 1.0, np.std([12, 11, 15], ddof=1)]),
])
def test_indicator_values(kind, params, expected):
    same(run(kind, [PRICES], **params), expected)


def test_volatility_divisor_is_the_stated_one():
    population = {**CONVENTIONS, "volatility_divisor": "population"}
    same(run("stdev", [PRICES], conventions=population, period=2), [NAN, 1, 0.5, 2])


def test_ema_both_starts():
    # smoothing 2/(3+1) = 0.5
    same(run("ema", [PRICES], period=3), [NAN, NAN, 11, 13])
    first = {**CONVENTIONS, "ema_start": "first_value"}
    same(run("ema", [PRICES], conventions=first, period=3), [NAN, NAN, 11, 13])
    long = frame(2, 4, 8)
    same(run("ema", [long], period=2), [NAN, 3, 3 + (2 / 3) * 5])
    same(run("ema", [long], conventions=first, period=2), [NAN, 2 + (2 / 3) * 2,
                                                           (10 / 3) + (2 / 3) * (8 - 10 / 3)])


def test_bands_and_min_max():
    centre, width = frame(100, 100), frame(2, NAN)
    same(run("band_above", [centre, width], factor=1.4, multiple=2), [105.6, NAN])
    same(run("band_below", [centre, width], factor=1.4, multiple=2), [94.4, NAN])
    same(run("min_of", [frame(1, 5), frame(3, NAN)]), [1, NAN])
    same(run("max_of", [frame(1, NAN), frame(3, 5)]), [3, NAN])


def test_missing_bars_skip_or_restart():
    holed = frame(1, 3, NAN, 5, 7)
    same(run("sma", [holed], "skip", period=2), [NAN, 2, NAN, 4, 6])
    same(run("sma", [holed], "restart", period=2), [NAN, 2, NAN, NAN, 6])
    with pytest.raises(ValueError, match="missing_bars"):
        run("sma", [holed], "fill", period=2)


def condition(op, *args):
    return Condition.model_validate({"op": op, "args": list(args)})


def test_comparisons_are_never_true_on_unknown_inputs():
    series = {"x": frame(1, NAN, 3), "y": frame(2, 2, 2)}
    true, known = evaluate(condition("gt", "x", "y"), series, "skip")
    assert values(true) == [False, False, True] and values(known) == [True, False, True]
    negated = Condition(op="not", args=[condition("gt", "x", "y")])
    assert values(evaluate(negated, series, "skip")[0]) == [True, False, False]


def test_cross_and_lag():
    series = {"x": frame(1, 3, 4, 1, 5), "y": frame(2, 2, 2, 2, 2)}
    assert values(evaluate(condition("cross_above", "x", "y"), series, "skip")[0]) == \
        [False, True, False, False, True]
    assert values(evaluate(condition("cross_below", "x", "y"), series, "skip")[0]) == \
        [False, False, False, True, False]
    lagged = condition("ge", "x", {"ref": "x", "lag": 1})
    assert values(evaluate(lagged, series, "skip")[0]) == [False, True, True, False, True]
    holed = {"x": frame(1, NAN, 2)}
    assert values(evaluate(condition("gt", "x", {"ref": "x", "lag": 1}), holed, "skip")[0])[2]
    assert not values(evaluate(condition("gt", "x", {"ref": "x", "lag": 1}), holed, "restart")[1])[2]


def test_sizing_and_cap():
    held = pd.concat([frame(1, 0, name="a"), frame(1, 1, name="b")], axis=1).astype(bool)
    assert fixed_weight(held, 0.2).iloc[1].tolist() == [0, 0.2]
    vol = pd.concat([frame(0.03, 0.01, name="a"), frame(0.0, 0.01, name="b")], axis=1)
    # the paper's example: 1.5% over 10 assets, 3% daily volatility, gives 5%
    weights = inverse_volatility(held, vol, 0.015, 10)
    assert weights.iloc[0].tolist() == pytest.approx([0.05, 0.0])     # zero volatility: no position
    per_day = inverse_volatility(held, vol, 0.015, pd.Series([10, 2], index=held.index))
    assert per_day.iloc[1].tolist() == pytest.approx([0.0, 0.75])
    capped = cap_gross_exposure(pd.DataFrame({"a": [3.0, 0.5, 0], "b": [1.0, 0.5, 0]}), 2.0)
    assert capped.values.tolist() == [[1.5, 0.5], [0.5, 0.5], [0, 0]]


def test_trailing_stop_only_moves_in_favour():
    same(next_stop(np.array([10, 10, NAN, 10]), np.array([12, 8, 7, NAN]), "long"), [12, 10, 7, 10])
    same(next_stop(np.array([10.0, 10]), np.array([12.0, 8]), "short"), [10, 8])


@pytest.mark.parametrize("side,tie,expected", [
    ("long", "stay_in_position", [True, False, False]), ("long", "exit", [True, True, False]),
    ("short", "stay_in_position", [False, False, True]), ("short", "exit", [False, True, True]),
])
def test_stop_hit_follows_the_users_tie_rule(side, tie, expected):
    assert stop_hit(np.array([9, 10, 11]), np.array([10, 10, 10]), tie, side).tolist() == expected


def test_every_catalogue_indicator_computes():
    for kind, cap in INDICATORS.items():
        params = {p: 2 for p in cap.params}
        compute_indicator(kind, [PRICES] * cap.inputs, params, CONVENTIONS, "skip")


@pytest.mark.parametrize("name", ["monthly_average", "century_industry_trends"])
def test_contract_indicators_start_exactly_at_their_warmup(name):
    folder = "tests/backtesting/fixtures" if name == "monthly_average" else "backtest_contracts"
    contract = load_contract(REPO / folder / f"{name}.json")
    for case in open_conventions(contract):
        contract.conventions.append(Convention(case=case, rule=CONVENTIONS[case], sources=["decision:t"]))
    report = CheckReport()
    _check_wiring(contract, report)
    rng = np.random.default_rng(1)
    close = pd.DataFrame(100 * np.cumprod(1 + rng.normal(0, 0.01, (80, 2)), axis=0), columns=["a", "b"],
                         index=pd.date_range("2020-01-01", periods=80, name="date"))
    series = compute_indicators(contract, {"close": close}, "skip")
    rules = [r for r in (contract.long.entry, contract.long.exit) if r]
    knowns = [evaluate(r.when, series, "skip")[1] for r in rules]
    needed = [series[s.level] for s in contract.stops]
    if contract.sizing.volatility:
        needed.append(series[contract.sizing.volatility])
    firsts = [int(k["a"].to_numpy().argmax()) for k in knowns] + \
             [int(f["a"].notna().to_numpy().argmax()) for f in needed]
    assert max(firsts) + 1 == report.warmup_bars


def test_no_indicator_looks_ahead():
    contract = load_contract(REPO / "backtest_contracts" / "century_industry_trends.json")
    for case in open_conventions(contract):
        contract.conventions.append(Convention(case=case, rule=CONVENTIONS[case], sources=["decision:t"]))
    rng = np.random.default_rng(2)
    close = pd.DataFrame({"a": 100 * np.cumprod(1 + rng.normal(0, 0.01, 90))},
                         index=pd.date_range("2020-01-01", periods=90, name="date"))
    spiked = close.copy()
    spiked.iloc[70:] *= 50
    before = compute_indicators(contract, {"close": close}, "skip")
    after = compute_indicators(contract, {"close": spiked}, "skip")
    for name in before:
        pd.testing.assert_frame_equal(before[name].iloc[:70], after[name].iloc[:70])
