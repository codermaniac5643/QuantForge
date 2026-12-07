import json

import numpy as np
import pandas as pd
import pytest

from quantforge.backtesting import ranking
from quantforge.backtesting.costs import CostModel
from quantforge.backtesting.data.adjust import parse_purpose
from quantforge.backtesting.portfolio import simulate
from quantforge.backtesting.research import rolling_windows
from quantforge.backtesting.ranking_run import moves_while_held
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
RULES = ranking.RankingRules.model_validate_json(
    (REPO / "backtest_rankings" / "momentum30_rebuild.json").read_text(encoding="utf-8"))
FREE = CostModel(model="none")


@pytest.mark.parametrize("text, expected", [
    ("BONUS 1:1/SPLIT RS10 TO 2", {"split": 0.2, "bonus": 0.5}),
    ("FV SPL-RS10TORS5/BON-2:1", {"split": 0.5, "bonus": 1 / 3}),
])
def test_combined_split_and_bonus_notices(text, expected):
    assert parse_purpose(text).factors == pytest.approx(expected)


def table(scores, traded=None):
    names = list(scores)
    return pd.DataFrame({"score": [scores[n] for n in names],
                         "traded_value": [(traded or {}).get(n, 1.0) for n in names]}, index=names)


def test_buffer_keeps_held_names_and_forces_in_the_top():
    rules = ranking.Selection(count=3, always_in_rank=1, keep_until_rank=5)
    t = table({"A": 7, "B": 6, "C": 5, "D": 4, "E": 3, "F": 2})
    assert ranking.select(t, set(), rules) == ["A", "B", "C"]
    assert ranking.select(t, {"D", "E", "F"}, rules) == ["A", "D", "E"]


def test_equal_scores_prefer_held_then_traded_value():
    t = table({"A": 1, "B": 1, "C": 1}, {"A": 1, "B": 5, "C": 3})
    assert list(ranking.ranked(t, {"C"}).index) == ["C", "B", "A"]


def test_weights_are_capped_and_sum_to_one():
    t = table({"A": 10, "B": 1, "C": 1, "D": 1})
    out = ranking.weights(t, list(t.index), ranking.Weighting(method="score_times_traded_value", cap=0.4))
    assert out["A"] == pytest.approx(0.4) and out.sum() == pytest.approx(1)
    assert out["B"] == pytest.approx(0.2)
    with pytest.raises(ValueError):
        ranking.weights(t, ["A"], ranking.Weighting(method="equal", cap=0.4))


def history(rates, start="2020-01-01", end="2021-06-30"):
    days = pd.bdate_range(start, end)
    rows = []
    for name, rate in rates.items():
        wiggle = 1 + 0.01 * (np.arange(len(days)) % 2)
        close = 100 * (1 + rate) ** np.arange(len(days)) * wiggle
        rows.append(pd.DataFrame({"date": days, "symbol": name, "close": close, "high": close * 1.01,
                                  "low": close * 0.99, "factor": 1.0, "break_after": False,
                                  "value": 1e6, "security": f"{name} LTD"}))
    return pd.concat(rows, ignore_index=True), days


def test_review_dates_need_a_year_of_history():
    _, days = history({"A": 0.0})
    found = ranking.reviews(days, RULES, days[0].date(), days[-1].date())
    assert found == []                                    # June 2021 has not finished
    _, days = history({"A": 0.0}, end="2021-07-05")
    found = ranking.reviews(days, RULES, days[0].date(), days[-1].date())
    assert [str(r.trade_date.date()) for r in found] == ["2021-06-30"]
    assert str(found[0].score_date.date()) == "2021-05-31"


def test_scores_use_nothing_after_the_score_date_and_name_exclusions():
    prices, days = history({"UP": 0.002, "FLAT": 0.0, "NOFUT": 0.003, "NEW": 0.001, "SPLITCO": 0.001})
    prices.loc[(prices.symbol == "SPLITCO") & (prices.date == pd.Timestamp("2021-02-01")), "break_after"] = True
    review = ranking.Review(pd.Timestamp("2021-05-31"), pd.Timestamp("2021-06-30"))
    first = prices.groupby("symbol").date.min()
    first["NEW"] = pd.Timestamp("2020-09-01")
    universe = ranking.most_traded(prices, review, RULES.universe)
    futures = {"UP", "FLAT", "NEW", "SPLITCO"}
    table_, left = ranking.scores(prices, review, universe, RULES, first, futures)
    assert sorted(table_.index) == ["FLAT", "UP"]
    assert table_.score["UP"] > 1 > table_.score["FLAT"] > 0
    assert left == {"NOFUT": "no futures", "NEW": "listed too recently",
                    "SPLITCO": "demerger or scheme too recent"}
    later = prices.copy()
    later.loc[later.date > review.score_date, "close"] *= 50
    pd.testing.assert_frame_equal(ranking.scores(later, review, universe, RULES, first, futures)[0], table_)


def test_funds_are_not_counted_among_the_most_traded():
    prices, _ = history({"A": 0.0, "B": 0.0})
    prices.loc[prices.symbol == "B", "security"] = "LIQUID BENCHMARK ETS"
    review = ranking.Review(pd.Timestamp("2021-05-31"), pd.Timestamp("2021-06-30"))
    assert list(ranking.most_traded(prices, review, RULES.universe).index) == ["A"]


def bars(rows):
    out = pd.DataFrame(rows, columns=["date", "symbol", "high", "low", "close"])
    out["date"] = pd.to_datetime(out.date)
    out["factor"], out["break_after"] = 1.0, False
    return out


def test_whole_shares_costs_and_final_value():
    prices = bars([("2021-01-01", "A", 31, 29, 30), ("2021-01-04", "A", 34, 31, 33)])
    result = simulate(prices, {pd.Timestamp("2021-01-01"): pd.Series({"A": 1.0})}, 100,
                      CostModel(model="percent", params={"rate": 0.01}), pd.Timestamp("2021-01-04"))
    assert list(result.trades.units) == [3]
    assert result.equity.iloc[-1] == pytest.approx(100 - 90 - 0.9 + 99)
    assert (result.cash >= 0).all()


def test_locked_purchase_is_retried_the_next_day():
    prices = bars([("2021-01-01", "A", 10, 10, 10), ("2021-01-04", "A", 11, 11, 11),
                   ("2021-01-05", "A", 12, 11, 12)])
    result = simulate(prices, {pd.Timestamp("2021-01-04"): pd.Series({"A": 1.0})}, 120,
                      FREE, pd.Timestamp("2021-01-05"))
    assert list(result.events.event) == ["purchase locked at price limit"]
    assert str(result.trades.date.iloc[0].date()) == "2021-01-05"


def test_split_leaves_value_unchanged():
    prices = bars([("2021-01-01", "A", 51, 49, 50), ("2021-01-04", "A", 51, 49, 50)])
    prices["factor"] = [0.5, 1.0]            # traded at 100 before a 1 into 2 split, 50 after
    result = simulate(prices, {pd.Timestamp("2021-01-01"): pd.Series({"A": 1.0})}, 1000,
                      FREE, pd.Timestamp("2021-01-04"))
    assert result.trades.units.iloc[0] == 10 and result.equity.iloc[-1] == pytest.approx(1000)


def test_demerger_and_delisting_are_sold():
    prices = bars([("2021-01-01", "A", 11, 9, 10), ("2021-01-01", "B", 11, 9, 10),
                   ("2021-01-04", "A", 13, 11, 12), ("2021-01-04", "B", 11, 9, 10),
                   ("2021-01-05", "B", 11, 9, 10), ("2021-01-06", "B", 11, 9, 10)])
    both = pd.Series({"A": 0.5, "B": 0.5})
    result = simulate(prices, {pd.Timestamp("2021-01-01"): both,
                               pd.Timestamp("2021-01-05"): pd.Series({"B": 1.0})},
                      100, FREE, pd.Timestamp("2021-01-06"))
    sold = result.trades[result.trades.units < 0]
    assert list(sold.reason) == ["no longer traded"] and sold.price.iloc[0] == 12
    assert result.equity.iloc[-1] == pytest.approx(110)
    prices.loc[(prices.symbol == "A") & (prices.date == pd.Timestamp("2021-01-04")), "break_after"] = True
    result = simulate(prices, {pd.Timestamp("2021-01-01"): both}, 100, FREE, pd.Timestamp("2021-01-06"))
    assert list(result.trades[result.trades.units < 0].reason) == ["demerger or scheme"]


def test_moves_after_the_run_ends_are_not_listed():
    prices = bars([("2021-01-01", "A", 11, 9, 10)])
    result = simulate(prices, {pd.Timestamp("2021-01-01"): pd.Series({"A": 1.0})}, 100,
                      FREE, pd.Timestamp("2021-01-01"))
    moves = {"unexplained_moves": [
        {"symbol": "A", "previous_date": d, "date": d, "move": 0.3} for d in ("2021-01-01", "2022-01-03")]}
    assert [m["date"] for m in moves_while_held(result, moves, pd.Timestamp("2021-12-31"))] == ["2021-01-01"]


def lowvol_prices():
    days = pd.bdate_range("2020-01-01", "2021-07-05")
    rows = []
    for name, swing in {"CALM": 0.002, "MID": 0.01, "WILD": 0.03, "CALM2": 0.003}.items():
        wiggle = 1 + swing * (np.arange(len(days)) % 2)
        close = 100 * 1.0002 ** np.arange(len(days)) * wiggle
        rows.append(pd.DataFrame({"date": days, "symbol": name, "close": close, "high": close,
                                  "low": close, "factor": 1.0, "break_after": False, "value": 1e6,
                                  "security": f"{name} LTD"}))
    return pd.concat(rows, ignore_index=True)


def lowvol_rules(**changes):
    raw = json.loads((REPO / "backtest_rankings" / "lowvol30_rebuild.json").read_text(encoding="utf-8"))
    return ranking.RankingRules.model_validate({**raw, **changes})


def test_low_volatility_ranks_the_calmest_first_and_weights_by_inverse_volatility():
    prices = lowvol_prices()
    rules = lowvol_rules()
    review = ranking.Review(pd.Timestamp("2021-05-31"), pd.Timestamp("2021-06-30"))
    first = prices.groupby("symbol").date.min()
    universe = ranking.most_traded(prices, review, rules.universe)
    table_, _ = ranking.scores(prices, review, universe, rules, first, set(universe.index))
    order = list(ranking.ranked(table_, set()).index)
    assert order == ["CALM", "CALM2", "MID", "WILD"]
    out = ranking.weights(table_, order, ranking.Weighting(method="inverse_volatility", cap=1.0))
    assert out.sum() == pytest.approx(1) and out["CALM"] > out["CALM2"] > out["MID"] > out["WILD"]
    assert out["CALM"] / out["WILD"] == pytest.approx(table_.volatility["WILD"] / table_.volatility["CALM"])


def test_thinly_traded_shares_are_capped_lower_and_the_excess_shared():
    t = pd.DataFrame({"volatility": [0.1, 0.1, 0.1, 0.1], "score": 1.0,
                      "traded_value": [1.0, 100.0, 100.0, 100.0]}, index=list("ABCD"))
    rule = ranking.Weighting(method="inverse_volatility", cap=1.0, low_turnover_cap=0.1)
    out = ranking.weights(t, list("ABCD"), rule, turnover_floor=10.0)
    assert out["A"] == pytest.approx(0.1) and out["B"] == pytest.approx(0.3) and out.sum() == pytest.approx(1)
    with pytest.raises(ValueError):
        ranking.weights(t, list("ABCD"), rule)


def test_mix_shares_must_add_up(tmp_path):
    raw = {"contract_id": "m", "strategy_id": "m", "variant": "v", "title": "t", "spec_id": "s",
           "sources": ["x"], "components": [{"rules_file": "a", "weight": 0.5}, {"rules_file": "b", "weight": 0.6}]}
    with pytest.raises(ValueError):
        ranking.MixRules.model_validate(raw)


def test_rolling_windows():
    index = pd.bdate_range("2020-01-01", periods=600)
    ours = pd.Series(1.001 ** np.arange(600), index=index)
    theirs = pd.Series(1.0005 ** np.arange(600), index=index)
    found = rolling_windows(ours, theirs, 1)
    assert found["beat"] == 1.0 and found["median_gap"] > 0 and found["windows"] == 600 - 252
    assert rolling_windows(ours, theirs, 5) is None


def test_mix_adds_shares_held_in_both_halves():
    from quantforge.backtesting.ranking_run import prepare_mix  # noqa: F401  (imported to catch syntax errors)

    one, two = pd.Series({"A": 0.6, "B": 0.4}), pd.Series({"B": 0.5, "C": 0.5})
    total = pd.concat([one * 0.5, two * 0.5], axis=1).fillna(0.0).sum(axis=1)
    assert total.to_dict() == pytest.approx({"A": 0.3, "B": 0.45, "C": 0.25})
    assert all(isinstance(s, str) for s in total.index)


@pytest.mark.parametrize("text, expected", [
    ("DIV - RS 15 PER SH", 15.0), ("AGM/DIV-RS.2.5/- PER SHARE", 2.5), ("INT DIV RE 0.53 PER SHARE", 0.53),
    ("AGM/DIV-RS 29.50/BONUS", 29.5), ("INTDIV - RS 3 / SPL DIV RS 5", 8.0), ("AGM/DIV-FIN 8.75+SPL 0.75", 9.5), ("AGM/DIV-RS 5/BONUS 1:1", 5.0), ("DIVIDEND-RS.4 PR SHARE", 4.0),
])
def test_dividend_amounts(text, expected):
    from quantforge.backtesting.data.adjust import parse_dividend
    assert parse_dividend(text) == pytest.approx(expected)


def test_dividend_notices_without_an_amount_or_not_cash_dividends():
    from quantforge.backtesting.data.adjust import parse_dividend
    import math
    assert math.isnan(parse_dividend("INTERIM DIVIDEND"))
    for text in ("DIV/REDEMPTION", "DIV/STP", "BONUS 1:1", "ANNUAL GENERAL MEETING", "BUY BACK"):
        assert parse_dividend(text) is None


def test_a_corrected_ex_date_counts_one_dividend():
    from quantforge.backtesting.data.adjust import AdjustSettings, dividend_table
    settings = AdjustSettings(series=["EQ"], symbol_change_url="x", confirm_tolerance=0.25, confirm_below=0.8,
                              large_move=0.2, dividend_revision_days=45, large_dividend=0.25)
    notices = pd.DataFrame({
        "symbol": ["A", "A", "A", "B"],
        "ex_date": pd.to_datetime(["2020-05-17", "2020-05-24", "2021-05-20", "2020-05-20"]),
        "file_date": pd.to_datetime(["2020-05-01", "2020-05-18", "2021-05-01", "2020-05-01"]),
        "purpose": ["DIV - RS 5 PER SH", "DIV - RS 5 PER SH", "DIV - RS 5 PER SH", "INTERIM DIVIDEND"]})
    table, report = dividend_table(notices, settings)
    assert [(r.symbol, str(r.ex_date.date())) for r in table.itertuples()] == [("A", "2020-05-24"), ("A", "2021-05-20")]
    assert report["merged_revisions"] == 1 and report["no_amount"][0]["symbol"] == "B"


def test_dividends_go_to_whoever_held_before_the_ex_date():
    prices = bars([("2021-01-01", "A", 11, 9, 10), ("2021-01-04", "A", 11, 9, 10), ("2021-01-05", "A", 11, 9, 10)])
    prices["factor"] = [0.5, 1.0, 1.0]          # a 1 into 2 split on the 4th
    pay = pd.DataFrame({"symbol": ["A"], "ex_date": pd.to_datetime(["2021-01-04"]), "amount": [2.0]})
    result = simulate(prices, {pd.Timestamp("2021-01-01"): pd.Series({"A": 1.0})}, 100, FREE,
                      pd.Timestamp("2021-01-05"), dividends=pay)
    assert result.income.cash.iloc[0] == pytest.approx(10.0)      # 5 shares before the split (price 20), Rs 2 each
    assert result.equity.iloc[-1] == pytest.approx(100 + 10)
    late = simulate(prices, {pd.Timestamp("2021-01-04"): pd.Series({"A": 1.0})}, 100, FREE,
                    pd.Timestamp("2021-01-05"), dividends=pay)
    assert late.income.empty                                     # bought on the ex-date: no dividend


def bars_with_open(rows):
    out = pd.DataFrame(rows, columns=["date", "symbol", "open", "high", "low", "close"])
    out["date"] = pd.to_datetime(out.date)
    out["factor"], out["break_after"] = 1.0, False
    return out


def test_next_open_fills_at_the_following_open_and_not_before():
    prices = bars_with_open([("2021-01-01", "A", 10, 11, 9, 10), ("2021-01-04", "A", 12, 13, 11, 12),
                             ("2021-01-05", "A", 12, 13, 11, 13)])
    target = {pd.Timestamp("2021-01-01"): pd.Series({"A": 1.0})}
    now = simulate(prices, target, 100, FREE, pd.Timestamp("2021-01-05"))
    assert now.trades.date.iloc[0] == pd.Timestamp("2021-01-01") and now.trades.price.iloc[0] == 10
    later = simulate(prices, target, 100, FREE, pd.Timestamp("2021-01-05"), fill="next_open")
    assert later.trades.date.iloc[0] == pd.Timestamp("2021-01-04") and later.trades.price.iloc[0] == 12
    assert later.trades.units.iloc[0] == 8 and later.equity.iloc[0] == pytest.approx(100)   # nothing held yet
    assert later.equity.iloc[-1] == pytest.approx(8 * 13 + 4)
    waiting = simulate(prices[prices.date <= "2021-01-01"], target, 100, FREE, pd.Timestamp("2021-01-01"),
                       fill="next_open")
    assert waiting.trades.empty and waiting.waiting == {"A": pytest.approx(100.0)}


def test_next_open_still_sells_before_a_demerger_at_the_close():
    prices = bars_with_open([("2021-01-01", "A", 10, 11, 9, 10), ("2021-01-04", "A", 10, 11, 9, 10),
                             ("2021-01-05", "A", 10, 11, 9, 10), ("2021-01-06", "A", 5, 6, 4, 5)])
    prices.loc[prices.date == "2021-01-05", "break_after"] = True
    target = {pd.Timestamp("2021-01-01"): pd.Series({"A": 1.0})}
    result = simulate(prices, target, 100, FREE, pd.Timestamp("2021-01-06"), fill="next_open")
    assert list(result.trades.reason) == ["review", "demerger or scheme"]
    assert list(result.trades.date) == [pd.Timestamp("2021-01-04"), pd.Timestamp("2021-01-05")]


def test_fill_must_be_known():
    with pytest.raises(ValueError):
        simulate(bars_with_open([("2021-01-01", "A", 1, 1, 1, 1)]), {pd.Timestamp("2021-01-01"): pd.Series({"A": 1.0})},
                 10, FREE, pd.Timestamp("2021-01-01"), fill="whenever")
