"""NSE daily files: resuming, fail-safes and parsing. No network."""

import io
import json
import zipfile
from datetime import date

import pandas as pd
import pytest

from quantforge.backtesting.data import nse
from quantforge.backtesting.data.store import DatasetError

SETTINGS = nse.NseSettings(
    url_template="https://example.test/PR{ddmmyy}.zip", delay_seconds=0, timeout_seconds=1,
    attempts=2, retry_wait_seconds=0, max_failed_dates_in_a_row=3,
    max_absent_weekdays_in_a_row=4, recheck_absent_days=7, max_bytes=1_000_000)
TODAY = date(2026, 3, 1)
HEADER = ("MKT,SERIES,SYMBOL,SECURITY,PREV_CL_PR,OPEN_PRICE,HIGH_PRICE,LOW_PRICE,"
          "CLOSE_PRICE,NET_TRDVAL,NET_TRDQTY,IND_SEC,CORP_IND,TRADES,HI_52_WK,LO_52_WK\n")


def daily_zip(day, ex_date="05/01/2026", close="101.00"):
    prices = (HEADER
              + "Y, , ,Nifty 50,  100,  100,  110,  90,  105,0,0,Y, ,0,1,1\n"
              + " , , ,SECURITIES, , , , , , , , , , , , \n"
              + f"N,EQ,ABC,ABC LTD, 100.00, 100.00, 102.00, 99.00, {close},1000,10,N, ,3,1,1\n")
    actions = ("SERIES,SYMBOL,SECURITY,RECORD_DT,BC_STRT_DT,BC_END_DT,EX_DT,ND_STRT_DT,ND_END_DT,PURPOSE\n"
               f"EQ,ABC,ABC LTD, , , ,{ex_date}, , ,BONUS 1:1   \n")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(f"Pd{day:%d%m%y}.csv", prices)
        archive.writestr(f"bc{day:%d%m%Y}.csv", actions)
    return buffer.getvalue()


class Server:
    def __init__(self):
        self.asked, self.override = [], {}

    def __call__(self, url):
        stem = url.rsplit("PR", 1)[1][:6]
        day = pd.to_datetime(stem, format="%d%m%y").date()
        self.asked.append(day)
        if day in self.override:
            answer = self.override[day]
            if isinstance(answer, BaseException):
                raise answer
            return answer
        return (404, b"") if day.weekday() >= 5 else (200, daily_zip(day))


def get(tmp_path, server, start=date(2026, 1, 5), end=date(2026, 1, 11)):
    return nse.download(tmp_path, start, end, SETTINGS, server, TODAY, sleep=lambda s: None)


def test_second_run_asks_for_nothing(tmp_path):
    first = get(tmp_path, Server())
    assert (first.downloaded, first.absent, first.complete) == (5, 2, True)
    server = Server()
    second = get(tmp_path, server)
    assert server.asked == [] and second.already_had == 5


@pytest.mark.parametrize("answer", [
    ConnectionError("network down"), (500, b""), (200, b"<html>blocked</html>"),
    (200, daily_zip(date(2026, 1, 5))[:60]), (200, daily_zip(date(2025, 1, 5))),
])
def test_a_bad_date_is_not_saved_and_is_tried_again(tmp_path, answer):
    server = Server()
    server.override[date(2026, 1, 7)] = answer
    report = get(tmp_path, server)
    assert list(report.failed) == ["2026-01-07"] and report.downloaded == 4
    assert not nse.raw_path(tmp_path, date(2026, 1, 7)).exists()
    server = Server()
    again = get(tmp_path, server)
    assert server.asked == [date(2026, 1, 7)] and again.complete
    assert nse.load_checkpoint(tmp_path)["failed"] == {}


def test_interrupted_run_carries_on_where_it_stopped(tmp_path):
    server = Server()
    server.override[date(2026, 1, 7)] = KeyboardInterrupt()
    assert get(tmp_path, server).stopped == "stopped by you"
    server = Server()
    get(tmp_path, server)
    assert server.asked[0] == date(2026, 1, 7)


@pytest.mark.parametrize("answer, asked", [((403, b""), 1), (ConnectionError("down"), 6)])
def test_run_stops_when_refused_or_offline(tmp_path, answer, asked):
    server = Server()
    server.override = {date(2026, 1, d): answer for d in range(5, 12)}
    report = get(tmp_path, server)
    assert report.stopped and len(server.asked) == asked


def test_many_absent_weekdays_stop_the_run_and_are_not_remembered(tmp_path):
    server = Server()
    server.override = {date(2026, 1, d): (404, b"") for d in range(5, 12)}
    assert "weekdays in a row" in get(tmp_path, server).stopped
    assert nse.load_checkpoint(tmp_path)["absent"] == {}


def test_a_recent_missing_file_is_asked_for_again(tmp_path):
    server = Server()
    server.override[date(2026, 2, 27)] = (404, b"")
    get(tmp_path, server, date(2026, 2, 27), date(2026, 2, 27))
    server = Server()
    assert get(tmp_path, server, date(2026, 2, 27), date(2026, 2, 27)).downloaded == 1


def test_lost_checkpoint_and_damaged_file_recover(tmp_path):
    get(tmp_path, Server())
    (nse.root(tmp_path) / "checkpoint.json").write_text("{half")
    server = Server()
    assert get(tmp_path, server).already_had == 5
    assert all(d.weekday() >= 5 for d in server.asked)
    nse.raw_path(tmp_path, date(2026, 1, 6)).write_bytes(b"junk")
    server = Server()
    assert get(tmp_path, server).downloaded == 1 and server.asked == [date(2026, 1, 6)]


def test_today_is_refused(tmp_path):
    with pytest.raises(DatasetError, match="before today"):
        get(tmp_path, Server(), TODAY, TODAY)


def test_build_reads_both_date_styles_and_skips_unchanged_years(tmp_path):
    server = Server()
    server.override[date(2026, 1, 6)] = (200, daily_zip(date(2026, 1, 6), ex_date="2026-01-09"))
    get(tmp_path, server)
    result = nse.build(tmp_path, SETTINGS.max_bytes)["2026"]
    assert result["days"] == 5 and result["rows"] == 10 and not result["unreadable"]
    prices = pd.read_parquet(nse.root(tmp_path) / "daily" / "2026.parquet")
    assert set(prices.security) == {"Nifty 50", "ABC LTD"}
    actions = pd.read_parquet(nse.root(tmp_path) / "actions" / "2026.parquet")
    assert actions.ex_date.notna().all() and set(actions.purpose) == {"BONUS 1:1"}
    assert nse.build(tmp_path, SETTINGS.max_bytes)["2026"]["skipped"]


@pytest.mark.parametrize("changes, message", [({"close": "abc"}, "non-numbers"),
                                              ({"ex_date": "Jan 5"}, "unknown date format")])
def test_build_reports_a_day_it_cannot_read(tmp_path, changes, message):
    server = Server()
    server.override[date(2026, 1, 6)] = (200, daily_zip(date(2026, 1, 6), **changes))
    get(tmp_path, server)
    result = nse.build(tmp_path, SETTINGS.max_bytes)["2026"]
    assert result["days"] == 4 and message in result["unreadable"]["2026-01-06"]


def supervised(tmp_path, server, **changes):
    waits = []
    settings = nse.NseSettings(**{**SETTINGS.__dict__, "max_restarts": 3, "restart_wait_seconds": 10, **changes})
    report = nse.download_until_done(tmp_path, date(2026, 1, 5), date(2026, 1, 11), settings, server,
                                     TODAY, sleep=waits.append)
    return report, [w for w in waits if w >= 10]


def test_a_temporary_outage_is_ridden_out_by_restarting(tmp_path):
    class Flaky(Server):
        def __call__(self, url):
            if len(self.asked) < 6:                    # down for the first three dates
                self.asked.append(None)
                raise ConnectionError("down")
            return super().__call__(url)

    report, waits = supervised(tmp_path, Flaky())
    assert report.complete and report.downloaded == 5 and waits == [10]


def test_restarts_are_limited(tmp_path):
    server = Server()
    server.override = {date(2026, 1, d): ConnectionError("down") for d in range(5, 12)}
    report, waits = supervised(tmp_path, server)
    assert not report.complete and waits == [10, 20, 30]


@pytest.mark.parametrize("changes, override, reason", [
    ({}, (403, b""), "refused"),
    ({"min_free_bytes": 10 ** 18}, None, "disk space"),
])
def test_no_restart_when_refused_or_the_disk_is_full(tmp_path, changes, override, reason):
    server = Server()
    if override:
        server.override = {date(2026, 1, 5): override}
    report, waits = supervised(tmp_path, server, **changes)
    assert reason in report.stopped and waits == []


def test_dates_that_fail_the_same_way_twice_end_the_run(tmp_path):
    server = Server()
    server.override = {date(2026, 1, 7): (200, daily_zip(date(2025, 1, 7)))}   # a wrong day's file
    report, waits = supervised(tmp_path, server)
    assert list(report.failed) == ["2026-01-07"] and waits == [10]
