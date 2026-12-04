"""One-minute bars: months, resuming, repeats and the quality report. No network."""

import json
from datetime import date, datetime, timezone

import pandas as pd
import pytest

from quantforge.backtesting.data.minutes import fetch_minutes, months, parse_minutes
from quantforge.backtesting.data.store import DatasetError

SETTINGS = {"url_template": "https://example.test/{key}/{end}/{start}", "start": "2024-01-01",
            "delay_seconds": 0, "attempts": 2, "retry_wait_seconds": 0,
            "instruments": {"etf": "NSE_EQ|X"}}


def candle(stamp, close=100.0, volume=5):
    return [f"{stamp}:00+05:30", close, close + 1, close - 1, close, volume, 0]


def body(candles):
    return 200, json.dumps({"status": "success", "data": {"candles": candles}}).encode()


JANUARY = [candle("2024-01-01T09:15"), candle("2024-01-01T09:16"), candle("2024-01-01T09:16"),
           candle("2024-01-02T09:15", volume=0)]
FEBRUARY = [candle("2024-02-01T09:15"), candle("2024-02-01T09:16"), candle("2024-02-01T09:17", 100),
            candle("2024-02-01T09:17", 101)]


class Server:
    def __init__(self, fail=None):
        self.asked, self.fail = [], fail

    def __call__(self, url):
        start = url.rsplit("/", 1)[1]
        self.asked.append(start)
        if start == self.fail:
            raise ConnectionError("down")
        return body({"2024-01-01": JANUARY, "2024-02-01": FEBRUARY}.get(start, []))


def run(tmp_path, server, end=date(2024, 3, 15)):
    return fetch_minutes("etf", SETTINGS, tmp_path, end, server, sleep=lambda s: None,
                         now=datetime(2026, 1, 1, tzinfo=timezone.utc))


def test_months_cover_the_range_across_a_year_end():
    assert months(date(2023, 12, 10), date(2024, 2, 5)) == [
        (date(2023, 12, 10), date(2023, 12, 31)), (date(2024, 1, 1), date(2024, 1, 31)),
        (date(2024, 2, 1), date(2024, 2, 5))]


def test_bars_are_saved_with_repeats_and_gaps_reported(tmp_path):
    folder, report = run(tmp_path, Server())
    frame = pd.read_parquet(folder / "data.parquet")
    assert len(frame) == 5 and frame.time.is_unique and str(frame.time.iloc[0]) == "2024-01-01 09:15:00"
    assert report["identical_copies_removed"] == 1
    assert report["minutes_left_out_as_copies_differ"] == ["2024-02-01 09:17:00"]
    assert report["months_without_bars"] == ["2024-03-01 to 2024-03-15"]
    assert report["full_day_bars"] == 2 and report["days_with_fewer_bars"] == {"2024-01-02": 1}
    assert report["bars_without_volume"] == 1
    assert json.loads((folder / "manifest.json").read_text())["rows"] == 5
    with pytest.raises(DatasetError, match="never overwritten"):
        run(tmp_path, Server())


def test_a_stopped_fetch_asks_only_for_what_is_missing(tmp_path):
    with pytest.raises(DatasetError, match="carry on"):
        run(tmp_path, Server(fail="2024-02-01"))
    assert not (tmp_path / "minute").exists()
    server = Server()
    run(tmp_path, server)
    assert server.asked == ["2024-02-01", "2024-03-01"]


def test_a_time_without_the_exchange_offset_is_refused():
    with pytest.raises(DatasetError, match="time zone"):
        parse_minutes(body([["2024-01-01T09:15:00+00:00", 1, 1, 1, 1, 1, 0]])[1])
