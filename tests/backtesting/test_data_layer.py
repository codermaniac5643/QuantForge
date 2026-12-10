"""Data layer (Milestone 20): store, parsers, checks, preparation. No network."""

import io
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from pydantic import ValidationError

from quantforge.backtesting.contract import load_contract
from quantforge.backtesting.data.checks import Thresholds, check_against_contract, check_data
from quantforge.backtesting.data.prepare import align, forward_fill, month_end, price_index
from quantforge.backtesting.data.sources import download, fetch, parse_french_table
from quantforge.backtesting.data.store import (
    DatasetError, DatasetInfo, list_datasets, load_dataset, write_dataset,
)

REPO = Path(__file__).resolve().parents[2]
LIMITS = Thresholds(stale_run_bars=3, large_move=0.5, max_calendar_gap_days=10)
NAN = np.nan

FRENCH = """This file was created using a test database.

  Average Value Weighted Returns -- Daily
,Agric,Food
19260701,   0.56,  -0.07
19260702, -99.99,   1.00

  Average Equal Weighted Returns -- Daily
,Agric,Food
19260701,   9.00,   9.00

Copyright
"""


def frame(values, start="2020-01-01", freq="D", columns=("a",)):
    rows = np.array(values, dtype=float).reshape(len(values), len(columns))
    return pd.DataFrame(rows, columns=list(columns),
                        index=pd.date_range(start, periods=len(rows), freq=freq, name="date"))


def info(**changes):
    data = dict(source="s", url="https://example.org/x", description="d", frequency="1d",
                kind="returns", adjustment="total_return", survivorship="free")
    return DatasetInfo(**{**data, **changes})


def stored(tmp_path, data, **changes):
    write_dataset(tmp_path, "d1", info(**changes), data, b"raw", "2026-01-01T00:00:00")
    return load_dataset(tmp_path, "d1")


def zipped(text, members=1):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for i in range(members):
            archive.writestr(f"f{i}.csv", text)
    return buffer.getvalue()


# --- store -------------------------------------------------------------------

def test_snapshot_round_trip_is_never_overwritten_or_silently_changed(tmp_path):
    data = frame([0.01, 0.02])
    loaded = stored(tmp_path, data)
    pd.testing.assert_frame_equal(loaded.frame, data, check_freq=False)
    with pytest.raises(DatasetError, match="never overwritten"):
        stored(tmp_path, data)
    frame([0.5, 0.5]).to_parquet(tmp_path / "d1" / "data.parquet")
    with pytest.raises(DatasetError, match="differs"):
        load_dataset(tmp_path, "d1")
    with pytest.raises(DatasetError, match="not in"):
        load_dataset(tmp_path, "nope")


def test_list_skips_folders_that_are_not_data_sets(tmp_path):
    stored(tmp_path, frame([0.01, 0.02]))
    (tmp_path / "charts").mkdir()                       # the chart store keeps its own manifest.json
    (tmp_path / "charts" / "manifest.json").write_text('{"built_at": "x", "through": "2026-12-04"}')
    assert [m.dataset_id for m in list_datasets(tmp_path)] == ["d1"]


@pytest.mark.parametrize("bad", [{"adjustment": None}, {"kind": "rate"},
                                 {"rate_basis": "annual"}])
def test_manifest_states_what_the_numbers_are(bad):
    with pytest.raises(ValidationError):
        info(**bad)


# --- sources -----------------------------------------------------------------

def test_french_table_takes_the_named_section_in_decimals():
    table = parse_french_table(FRENCH, "Average Value Weighted Returns -- Daily")
    assert list(table.columns) == ["Agric", "Food"] and len(table) == 2
    assert table.iloc[0].tolist() == pytest.approx([0.0056, -0.0007])
    assert np.isnan(table.iloc[1, 0])


@pytest.mark.parametrize("text,section", [
    (FRENCH, "No Such Section"),
    (FRENCH.replace("   1.00", "   1.00,  2.00"), "Average Value Weighted Returns -- Daily"),
    ("no table", None),
])
def test_french_table_refuses_surprises(text, section):
    with pytest.raises(DatasetError):
        parse_french_table(text, section)


def test_fetch_builds_a_dated_snapshot(tmp_path):
    sources = {"x": {"parser": "french_returns",
                     "options": {"section": "Average Value Weighted Returns -- Daily"},
                     "info": info().model_dump()}}
    manifest = fetch("x", sources, tmp_path, downloader=lambda url: zipped(FRENCH),
                     now=datetime(2026, 1, 2, tzinfo=timezone.utc))
    assert manifest.dataset_id == "x_20260102" and manifest.rows == 2
    with pytest.raises(DatasetError, match="one reasonably sized file"):
        fetch("x", sources, tmp_path, downloader=lambda url: zipped(FRENCH, members=2))
    with pytest.raises(DatasetError, match="unknown source"):
        fetch("y", sources, tmp_path)


def test_only_https_downloads():
    with pytest.raises(DatasetError, match="https"):
        download("http://example.org/x")


def test_annual_rate_source(tmp_path):
    sources = {"r": {"parser": "fred_annual_rate", "options": {"series": "TB3MS", "column": "tbill"},
                     "info": info(kind="rate", adjustment=None, rate_basis="annual",
                                  frequency="1mo", survivorship="not_applicable").model_dump()}}
    raw = b"observation_date,TB3MS\n1934-01-01,0.72\n1934-02-01,.\n"
    manifest = fetch("r", sources, tmp_path, downloader=lambda url: raw)
    values = load_dataset(tmp_path, manifest.dataset_id).frame["tbill"]
    assert values.iloc[0] == pytest.approx(0.0072) and np.isnan(values.iloc[1])


# --- checks ------------------------------------------------------------------

def report_for(tmp_path, data, **changes):
    loaded = stored(tmp_path, data, **changes)
    return check_data(loaded.frame, loaded.manifest, LIMITS)


def test_clean_data_has_nothing_to_say(tmp_path):
    report = report_for(tmp_path, frame([0.01, -0.02, 0.03]))
    assert report.errors == [] and report.warnings == []


@pytest.mark.parametrize("spoil,expected", [
    (lambda d: d.iloc[[0, 0, 1, 2]], "duplicate"),
    (lambda d: d.iloc[::-1], "not in order"),
    (lambda d: d.tz_localize("UTC"), "timezone"),
    (lambda d: d.rename(columns={"a": "b"}), "columns differ"),
    (lambda d: d.iloc[:2], "rows or date range"),
])
def test_checks_refuse_damaged_data(tmp_path, spoil, expected):
    loaded = stored(tmp_path, frame([0.01, 0.02, 0.03]))
    errors = check_data(spoil(loaded.frame), loaded.manifest, LIMITS).errors
    assert any(expected in e for e in errors), errors


@pytest.mark.parametrize("values,changes,expected", [
    ([10, 0, 11], {"kind": "levels"}, "zero or negative"),
    ([10, -5, 11], {"kind": "levels", "adjustment": "price"}, "zero or negative"),
    ([0.1, -1.0, 0.1], {}, "-100%"),
    ([0.1, np.inf, 0.1], {}, "infinite"),
])
def test_checks_refuse_impossible_values(tmp_path, values, changes, expected):
    assert any(expected in e for e in report_for(tmp_path, frame(values), **changes).errors)


def test_empty_series_is_refused(tmp_path):
    data = frame([[0.1, NAN], [0.1, NAN]], columns=("a", "b"))
    assert any("b has no values" in e for e in report_for(tmp_path, data).errors)


def test_checks_report_late_early_holes_stale_and_large_moves(tmp_path):
    data = frame([[NAN, 0.1], [0.9, 0.0], [NAN, 0.0], [0.1, 0.0], [0.1, NAN]], columns=("a", "b"))
    text = " | ".join(report_for(tmp_path, data).warnings)
    for expected in ("start later: a", "stop early: b", "inside a series: a 1",
                     "unchanged bars: b 3", "moves over 50% in one bar: a 1"):
        assert expected in text


def test_calendar_gap_is_reported(tmp_path):
    data = frame([0.1, 0.1])
    data.index = pd.DatetimeIndex(["2020-01-01", "2020-03-01"], name="date")
    assert any("calendar gaps" in w for w in report_for(tmp_path, data).warnings)


def test_data_must_fit_the_contract(tmp_path):
    century = load_contract(REPO / "backtest_contracts" / "century_industry_trends.json")
    names = tuple(f"i{n}" for n in range(48))
    good = stored(tmp_path, frame([[0.01] * 48], columns=names)).manifest
    assert check_against_contract(century, good) == []
    wrong = good.model_copy(update={"adjustment": "price", "frequency": "1mo", "columns": ["a"]})
    errors = " | ".join(check_against_contract(century, wrong))
    assert "total_return" in errors and "daily" in errors and "48 series" in errors
    rate = good.model_copy(update={"kind": "rate"})
    assert check_against_contract(century, rate)


# --- preparation -------------------------------------------------------------

def test_price_index_from_returns_marks_holes_but_not_late_starts():
    prices, gaps = price_index(frame([NAN, 0.10, NAN, -0.50]))
    assert np.isnan(prices["a"].iloc[0]) and np.isnan(prices["a"].iloc[2])
    assert prices["a"].iloc[[1, 3]].tolist() == pytest.approx([110.0, 55.0])
    assert gaps["a"].tolist() == [False, False, True, False]


def test_forward_fill_is_limited_and_stays_inside_the_series():
    levels = frame([NAN, 10, NAN, NAN, 12, NAN])
    filled, mask = forward_fill(levels, 1)
    assert filled["a"].iloc[[1, 2, 4]].tolist() == [10, 10, 12]
    assert np.isnan(filled["a"].iloc[[0, 3, 5]]).all()
    assert mask["a"].tolist() == [False, False, True, False, False, False]
    assert not forward_fill(levels, 0)[1].any().any()
    with pytest.raises(TypeError):
        forward_fill(levels)  # the limit is always chosen


def test_month_end_uses_each_series_last_value_and_drops_an_unfinished_month():
    data = pd.DataFrame(
        {"a": [1.0, 2.0, 3.0, 4.0], "b": [5.0, NAN, 7.0, 8.0]},
        index=pd.DatetimeIndex(["2020-01-30", "2020-01-31", "2020-02-28", "2020-03-02"], name="date"))
    closes = month_end(data)
    assert list(closes.index.strftime("%m-%d")) == ["01-31", "02-28"]
    assert closes["a"].tolist() == [2.0, 3.0] and closes["b"].tolist() == [5.0, 7.0]


def test_align_keeps_holidays_empty():
    joined = align([frame([1, 2]), frame([3], start="2020-01-02", columns=("b",))])
    assert np.isnan(joined["b"].iloc[0]) and joined["b"].iloc[1] == 3
    with pytest.raises(ValueError, match="twice"):
        align([frame([1]), frame([2])])


def test_imported_price_files_become_one_snapshot(tmp_path):
    from quantforge.backtesting.data.importer import import_prices

    (tmp_path / "a.csv").write_text("Date,Adj Close\n2020-01-03,11\n2020-01-02,10\n")
    (tmp_path / "b.csv").write_text("Date,Adj Close\n2020-01-03,20\n")
    files = {"a": tmp_path / "a.csv", "b": tmp_path / "b.csv"}
    manifest = import_prices("etf", files, info(kind="levels"), tmp_path / "store", "Date", "Adj Close")
    data = load_dataset(tmp_path / "store", manifest.dataset_id).frame
    assert data["a"].tolist() == [10, 11] and np.isnan(data["b"].iloc[0])
    with pytest.raises(DatasetError, match="no column"):
        import_prices("etf2", files, info(kind="levels"), tmp_path / "store", "Date", "Close")
    (tmp_path / "b.csv").write_text("Date,Adj Close\n2020-01-03,20\n2020-01-03,21\n")
    with pytest.raises(DatasetError, match="twice"):
        import_prices("etf3", files, info(kind="levels"), tmp_path / "store", "Date", "Adj Close")


def test_data_must_name_the_contract_assets(tmp_path):
    monthly = load_contract(Path("tests/backtesting/fixtures/monthly_average.json"))
    names = tuple(monthly.universe.assets)
    right = stored(tmp_path / "right", frame([[1.0] * 5, [2.0] * 5], columns=names),
                   kind="levels", adjustment="total_return")
    assert check_against_contract(monthly, right.manifest) == []
    wrong = stored(tmp_path / "wrong", frame([[1.0] * 5, [2.0] * 5], columns=("spy",) + names[1:]),
                   kind="levels", adjustment="total_return")
    assert "asset_a" in " ".join(check_against_contract(monthly, wrong.manifest))


def test_imported_open_and_low_are_adjusted_like_the_close(tmp_path):
    from quantforge.backtesting.data.importer import import_prices
    csv = tmp_path / "a.csv"
    csv.write_text("Date,Low,Close,Adj\n2020-01-02,90,100,50\n2020-01-03,99,110,55\n")
    import_prices("low_x", {"a": csv}, info(kind="levels", survivorship="not_applicable"), tmp_path,
                  "Date", "Low", adjust=("Adj", "Close"))
    assert list(load_dataset(tmp_path, "low_x").frame["a"]) == pytest.approx([45.0, 49.5])
