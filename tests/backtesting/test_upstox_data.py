"""Index history from Upstox: windows, repeats and resuming. No network."""

import json
from datetime import date, datetime, timezone
from urllib.parse import unquote

import pytest

from quantforge.backtesting.data.store import DatasetError, load_dataset
from quantforge.backtesting.data.upstox import fetch_indices, windows

SETTINGS = {
    "url_template": "https://example.test/{key}/{end}/{start}", "start": "2000-01-01",
    "years_per_request": 10, "repeat_tolerance": 0.0005, "delay_seconds": 0, "attempts": 2,
    "retry_wait_seconds": 0, "groups": {"g": {"a": "X|A", "b": "X|B"}},
}


def body(*candles):
    return 200, json.dumps({"status": "success", "data": {"candles": [list(c) for c in candles]}}).encode()


def candle(stamp, close):
    return [stamp, close, close + 1, close - 1, close, 0, 0]


class Server:
    def __init__(self):
        self.asked, self.fail = [], None

    def __call__(self, url):
        self.asked.append(unquote(url))
        key, start = self.asked[-1].split("/")[-3], self.asked[-1].rsplit("/", 1)[1]
        if key == self.fail:
            raise ConnectionError("down")
        if start.startswith("2000"):
            return body(candle("2005-01-03T09:00:00", 100))
        if key == "X|B":
            return body(candle("2010-01-04T08:00:00", 100), candle("2010-01-04T09:00:00", 100.01),
                        candle("2010-01-05T08:00:00", 100), candle("2010-01-05T09:00:00", 110))
        return body(candle("2010-01-04T09:00:00", 200), candle("2010-01-05T09:00:00", 201))


def run(tmp_path, server):
    return fetch_indices("g", SETTINGS, tmp_path, date(2012, 6, 1), server, sleep=lambda s: None,
                         now=datetime(2026, 1, 1, tzinfo=timezone.utc))


def test_windows_cover_the_range_without_overlap():
    assert windows(date(2000, 1, 1), date(2026, 12, 2), 10) == [
        (date(2000, 1, 1), date(2009, 12, 31)), (date(2010, 1, 1), date(2019, 12, 31)),
        (date(2020, 1, 1), date(2026, 12, 2))]


def test_repeats_that_agree_are_kept_and_disputed_dates_are_left_missing(tmp_path):
    manifests, problems = run(tmp_path, Server())
    assert [m.dataset_id for m in manifests] == ["nse_g_20260101", "nse_g_open_20260101", "nse_g_low_20260101"]
    close = load_dataset(tmp_path, "nse_g_20260101").frame
    assert list(close.a) == [100, 200, 201]
    assert close.b.iloc[1] == 100.01 and close.b.isna().iloc[2]
    assert problems["b"] == {"repeated_dates_agreeing": 1, "dates_left_missing": ["2010-01-05"]}


def test_a_stopped_fetch_asks_only_for_what_is_missing(tmp_path):
    server = Server()
    server.fail = "X|B"
    with pytest.raises(DatasetError, match="carry on"):
        run(tmp_path, server)
    server = Server()
    run(tmp_path, server)
    assert all("X|B" in url for url in server.asked) and len(server.asked) == 2
