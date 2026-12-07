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


def _calendar(entries, years=2026, minimum=1):
    from quantforge.backtesting.data import calendar as cal

    settings = cal.CalendarSettings(url="x", exchange="NSE", folder="c", min_entries_per_year=minimum,
                                    attempts=1, retry_wait_seconds=0)
    return cal.Calendar({e["date"]: e for e in entries}, settings)


def _holiday(day, kind="TRADING_HOLIDAY", closed=("NSE",), open_=()):
    return {"date": day, "type": kind, "closed": list(closed), "open": list(open_), "description": ""}


def test_calendar_last_trading_day_and_special_sessions():
    from datetime import date as d

    c = _calendar([_holiday("2026-12-31"), _holiday("2026-02-08", "SPECIAL_TIMING", (), ("NSE",))])
    assert c.last_trading_day(2026, 12) == (d(2026, 12, 30), True)        # the 31st is a holiday
    assert c.is_trading_day(d(2026, 2, 8)) is True                       # a Sunday session
    assert c.is_trading_day(d(2026, 2, 7)) is False                      # an ordinary Saturday
    assert c.last_trading_day(2027, 3) == (d(2027, 3, 31), False)         # not published: a guess, flagged
    assert c.is_trading_day(d(2027, 3, 31)) is None
    assert c.next_trading_day(d(2026, 12, 30)) == (d(2027, 1, 1), False)


def test_calendar_needs_enough_entries_to_trust_a_year():
    one = _calendar([_holiday("2026-01-26")], minimum=10)
    assert one.known_years == set() and one.last_day_of(pd.Period("2026-12")) is None


def test_calendar_disagreements_with_files():
    from datetime import date as d

    c = _calendar([_holiday("2026-01-26")])
    weekdays = {x.date() for x in pd.bdate_range("2026-01-01", "2026-01-31")}
    assert c.disagreements(weekdays - {d(2026, 1, 26)}, 2026, d(2026, 1, 31)) == []
    found = c.disagreements(weekdays, 2026, d(2026, 1, 31))              # the 26th wrongly has a file
    assert len(found) == 1 and found[0].startswith("2026-01-26")


def test_review_happens_on_the_last_trading_day_when_the_calendar_says_so():
    from quantforge.backtesting import ranking as rk

    import json
    from pathlib import Path

    rules = rk.RankingRules.model_validate(json.loads(
        (Path(__file__).resolve().parents[2] / "backtest_rankings" / "lowvol30_rebuild.json").read_text()))
    days = pd.bdate_range("2020-01-01", "2021-06-30")
    start, end = days[0].date(), days[-1].date()
    assert [str(r.trade_date.date()) for r in rk.reviews(days, rules, start, end)][-1] == "2021-03-31"
    known = lambda month: pd.Timestamp("2021-06-30") if month == pd.Period("2021-06") else None
    got = rk.reviews(days, rules, start, end, known)
    assert str(got[-1].trade_date.date()) == "2021-06-30"
    not_last = lambda month: pd.Timestamp("2021-07-02") if month == pd.Period("2021-06") else None
    assert str(rk.reviews(days, rules, start, end, not_last)[-1].trade_date.date()) == "2021-03-31"


def test_refreshing_reference_lists_keeps_the_old_copy(tmp_path):
    from datetime import date as d

    from quantforge.backtesting.data import adjust

    settings = adjust.AdjustSettings(series=["EQ"], symbol_change_url="https://x/a", securities_url="https://x/b",
                                     confirm_tolerance=0.25, confirm_below=0.8, large_move=0.2,
                                     dividend_revision_days=45, large_dividend=0.25)
    changes = b"NAME,OLD,NEW,DATE\nCo,AAA,BBB,01-JAN-2020\n"
    faces = b"SYMBOL,NAME OF COMPANY, SERIES, FACE VALUE\nBBB,Co,EQ,10\n"
    pages = {"https://x/a": changes, "https://x/b": faces}
    get = lambda url: (200, pages[url])
    root = tmp_path / "nse"
    assert adjust.refresh_reference(tmp_path, settings, get, d(2026, 1, 1)) == ["symbolchange.csv", "securities.csv"]
    assert adjust.refresh_reference(tmp_path, settings, get, d(2026, 1, 2)) == []
    pages["https://x/b"] = faces.replace(b",10", b",5")
    assert adjust.refresh_reference(tmp_path, settings, get, d(2026, 1, 3)) == ["securities.csv"]
    assert (root / "reference_history" / "securities.csv.20260103").read_bytes() == faces
