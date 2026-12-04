"""Total-return history from NSE Indices. No network."""

import json
from datetime import date, datetime, timezone

import pytest

from quantforge.backtesting.data.niftyindices import fetch_total_return, parse_total_return, request_body
from quantforge.backtesting.data.store import DatasetError, load_dataset

SETTINGS = {"url": "https://example.test/tri", "start": "2024-01-01", "delay_seconds": 0, "attempts": 2,
            "retry_wait_seconds": 0, "indices": {"nifty_50": "Nifty 50"}}


def answer(*rows, name="Nifty 50"):
    return 200, json.dumps([{"Index Name": name, "Date": d, "TotalReturnsIndex": v} for d, v in rows]).encode()


class Server:
    def __init__(self, fail=None):
        self.asked, self.fail = [], fail

    def __call__(self, url, body):
        year = 2024 if "-2024','endDate" in body.decode() else 2025
        self.asked.append(year)
        if self.fail and year == self.fail[0]:
            return self.fail[1]
        return answer((f"02 Jan {year}", "101.5"), (f"01 Jan {year}", "1,000.0"))


def run(tmp_path, server):
    return fetch_total_return("nifty_50", SETTINGS, tmp_path, date(2025, 6, 30), server,
                              sleep=lambda s: None, now=datetime(2026, 1, 1, tzinfo=timezone.utc))


def test_the_request_names_the_index_and_dates():
    inner = json.loads(request_body("Nifty 50", date(2025, 1, 1), date(2025, 1, 31)))["cinfo"]
    assert "'startDate':'01-Jan-2025','endDate':'31-Jan-2025'" in inner and "'indexName':'Nifty 50'" in inner


def test_years_are_joined_into_one_dated_series(tmp_path):
    manifest = run(tmp_path, Server())
    data = load_dataset(tmp_path, manifest.dataset_id)
    assert data.manifest.adjustment == "total_return"
    assert list(data.frame.nifty_50) == [1000.0, 101.5, 1000.0, 101.5]


def test_a_stopped_fetch_resumes(tmp_path):
    with pytest.raises(DatasetError, match="carry on"):
        run(tmp_path, Server((2025, (500, b"x"))))
    server = Server()
    run(tmp_path, server)
    assert server.asked == [2025]


def test_a_refusal_is_not_retried(tmp_path):
    server = Server((2024, (403, b"")))
    with pytest.raises(DatasetError, match="refused"):
        run(tmp_path, server)
    assert server.asked == [2024]


@pytest.mark.parametrize("reply, message", [
    (answer(("01 Jan 2024", "1"), name="Nifty Bank"), "not 'Nifty 50'"),
    (answer(("01 Jan 2023", "1")), "outside"),
    (answer(("01 Jan 2024", "1"), ("01 Jan 2024", "2")), "twice"),
    ((200, b"<html>"), "unreadable"),
])
def test_wrong_answers_are_refused(reply, message):
    with pytest.raises(DatasetError, match=message):
        parse_total_return(reply[1], "Nifty 50", date(2024, 1, 1), date(2024, 12, 31))
