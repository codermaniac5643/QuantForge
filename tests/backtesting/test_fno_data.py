import io
import zipfile
from datetime import date

import pandas as pd
import pytest

from quantforge.backtesting.data import fno, nse
from quantforge.backtesting.data.store import DatasetError

SETTINGS = fno.FnoSettings(
    url_templates=["https://x/old/{yyyy}/{MON}/{ddMONyyyy}", "https://x/new/{yyyymmdd}"],
    start="2020-01-01", review_months=[6, 12])
LIMITS = nse.NseSettings(
    url_template="https://x/{ddmmyy}", delay_seconds=0, timeout_seconds=1, attempts=2,
    retry_wait_seconds=0, max_failed_dates_in_a_row=5, max_absent_weekdays_in_a_row=10,
    recheck_absent_days=7, max_bytes=100000, max_restarts=3)
JUNE, DECEMBER = date(2020, 6, 30), date(2020, 12, 31)


def zipped(text):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("fo.csv", text)
    return buffer.getvalue()


def old_file(stamp):
    return zipped("INSTRUMENT,SYMBOL,TIMESTAMP,\n"
                  f"FUTSTK,ACC,{stamp},\nFUTSTK,ACC,{stamp},\n"
                  f"OPTSTK,ONLYOPT,{stamp},\nFUTIDX,NIFTY,{stamp},\n")


def new_file(stamp):
    return zipped(f"TradDt,FinInstrmTp,TckrSymb\n{stamp},STF,ZOMATO\n{stamp},IDF,NIFTY\n")


@pytest.fixture
def data_dir(tmp_path):
    folder = tmp_path / "nse" / "daily"
    folder.mkdir(parents=True)
    days = ["2019-12-31", "2020-06-29", "2020-06-30", "2020-09-30", "2020-12-31",
            "2021-06-15"]                      # June 2021 has not finished
    pd.DataFrame({"date": pd.to_datetime(days)}).to_parquet(folder / "2020.parquet")
    return tmp_path


def server(pages, calls):
    def get(url):
        calls.append(url)
        answer = pages.get(url, (404, b""))
        return answer if isinstance(answer, tuple) else (200, answer)
    return get


PAGES = {"https://x/old/2020/JUN/30JUN2020": old_file("30-JUN-2020"),
         "https://x/new/20201231": new_file("2020-12-31")}


def run(data_dir, pages, calls):
    return fno.fetch(data_dir, SETTINGS, LIMITS, server(pages, calls), sleep=lambda s: None)


def test_review_dates_are_last_days_of_finished_months(data_dir):
    assert fno.review_dates(data_dir, SETTINGS) == [JUNE, DECEMBER]


def test_both_layouts_keep_stock_futures_only(data_dir):
    report = run(data_dir, PAGES, [])
    assert report["missing"] == [] and report["stopped"] is None
    table = pd.read_parquet(data_dir / "nse" / "fno" / "members.parquet")
    assert list(table["symbol"]) == ["ACC", "ZOMATO"]


def test_second_run_asks_for_nothing_and_damage_is_fetched_again(data_dir):
    run(data_dir, PAGES, [])
    calls = []
    run(data_dir, PAGES, calls)
    assert calls == []
    fno.raw_path(data_dir, JUNE).write_bytes(b"half")
    assert run(data_dir, PAGES, calls)["saved"] == 2
    assert calls == ["https://x/old/2020/JUN/30JUN2020"]


def test_file_for_another_date_is_not_saved(data_dir):
    pages = {**PAGES, "https://x/old/2020/JUN/30JUN2020": old_file("29-JUN-2020")}
    report = run(data_dir, pages, [])
    assert report["missing"] == ["2020-06-30"]
    assert not fno.raw_path(data_dir, JUNE).exists()


def test_refusal_stops_at_once(data_dir):
    calls = []
    report = run(data_dir, {"https://x/old/2020/JUN/30JUN2020": (403, b"")}, calls)
    assert "refused" in report["stopped"] and len(calls) == 1


def test_permanent_failure_is_not_restarted_for_ever(data_dir):
    calls = []
    run(data_dir, {}, calls)
    assert len(calls) == 8                     # two dates, two addresses, two passes


def test_missing_daily_tables(tmp_path):
    with pytest.raises(DatasetError):
        fno.review_dates(tmp_path, SETTINGS)
