from datetime import date

import numpy as np
import pandas as pd
import pytest

from quantforge.backtesting import paper
from quantforge.backtesting.costs import CostModel
from quantforge.backtesting.engine import Market, Order
from quantforge.backtesting.engine import simulate as engine_simulate
from quantforge.backtesting.portfolio import simulate

FREE = CostModel(model="none")
DAYS = ["2021-01-01", "2021-01-04", "2021-01-05"]


def bars(rows):
    out = pd.DataFrame(rows, columns=["date", "symbol", "high", "low", "close"])
    out["date"] = pd.to_datetime(out.date)
    out["factor"], out["break_after"] = 1.0, False
    return out


def prices():
    return bars([(d, "A", c + 1, c - 1, c) for d, c in zip(DAYS, (10, 11, 12))])


def source(frame, delisted_known=False):
    def run(through):
        end = pd.Timestamp(through)
        r = simulate(frame[frame.date <= end], {pd.Timestamp(DAYS[0]): pd.Series({"A": 1.0})}, 100,
                     FREE, end, delisted_known=delisted_known)
        values = pd.DataFrame({"equity": r.equity, "cash": r.cash, "costs": r.costs})
        return paper.Snapshot(r.trades, values, r.open_positions)
    return run


def account(folder):
    made = paper.PaperAccount(
        account_id="a", kind="ranking", definition="d", experiment="e", cost_profile="c",
        start=date(2021, 1, 1), starting_capital=100, rules_hash="h", opened_at="t")
    return paper.open_account(folder, made)


def test_day_by_day_replay_matches_one_run(tmp_path):
    folder = account(tmp_path)
    days = [date.fromisoformat(d) for d in DAYS]
    assert paper.replay(folder, source(prices()), days) == 3
    assert paper.compare(folder, source(prices(), True)(days[-1])) == []
    ledger = paper.load_ledger(folder)
    assert [f["units"] for f in ledger["fills"]] == [10.0]
    assert ledger["values"][-1]["equity"] == pytest.approx(120)
    assert ledger["holdings"][0]["value"] == pytest.approx(120)
    assert paper.replay(folder, source(prices()), days) == 0


def test_changed_history_writes_nothing(tmp_path):
    folder = account(tmp_path)
    paper.advance(folder, source(prices()), date(2021, 1, 4))
    before = (folder / "ledger.json").read_bytes()
    revised = prices()
    revised.loc[0, "close"] = 9.5
    with pytest.raises(paper.PaperError, match="history changed"):
        paper.advance(folder, source(revised), date(2021, 1, 5))
    assert (folder / "ledger.json").read_bytes() == before


def test_no_going_back_and_no_second_account(tmp_path):
    folder = account(tmp_path)
    paper.advance(folder, source(prices()), date(2021, 1, 5))
    with pytest.raises(paper.PaperError, match="already recorded"):
        paper.advance(folder, source(prices()), date(2021, 1, 4))
    with pytest.raises(paper.PaperError, match="already exists"):
        account(tmp_path)


def test_rules_hash_ignores_dates_but_not_rules():
    one = paper.rules_hash({"n": 30}, {"start": "a", "whole_shares": True}, {"rate": 1})
    assert one == paper.rules_hash({"n": 30}, {"start": "b", "whole_shares": True}, {"rate": 1})
    assert one != paper.rules_hash({"n": 29}, {"start": "a", "whole_shares": True}, {"rate": 1})


def test_a_missing_price_is_not_assumed_to_be_a_delisting():
    frame = bars([("2021-01-01", "A", 11, 9, 10), ("2021-01-01", "B", 11, 9, 10),
                  ("2021-01-04", "B", 11, 9, 10)])
    targets = {pd.Timestamp("2021-01-01"): pd.Series({"A": 1.0}),
               pd.Timestamp("2021-01-04"): pd.Series({"B": 1.0})}
    result = simulate(frame, targets, 100, FREE, pd.Timestamp("2021-01-04"), delisted_known=False)
    assert list(result.trades.asset) == ["A"]
    assert "no price: order waiting" in set(result.events.event)
    known = simulate(frame, targets, 100, FREE, pd.Timestamp("2021-01-04"))
    assert list(known.trades.reason)[1] == "no longer traded"


def test_a_paper_account_trades_on_its_last_bar():
    index = pd.to_datetime(DAYS[:2])
    market = Market(pd.DataFrame({"A": [10.0, 11.0]}, index=index))

    def decide(view):
        return Order(np.array([1.0]), {}) if view.bar == 1 else None

    kept = dict(fill_mode="signal_close", costs=FREE, starting_capital=100, held_without_price="hold")
    assert engine_simulate(market, decide, **kept).trades.empty
    assert len(engine_simulate(market, decide, **kept, fill_last_bar=True).trades) == 1
