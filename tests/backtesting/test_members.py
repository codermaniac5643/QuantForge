"""Index membership read from the flag in daily price rows. No network."""

import pandas as pd
import pytest

from quantforge.backtesting.data.members import build_members, flagged_members, summarise
from quantforge.backtesting.data.store import DatasetError


def prices(day, rows):
    return pd.DataFrame([(pd.Timestamp(day), *r) for r in rows],
                        columns=["date", "symbol", "series", "index_flag"])


DAYS = pd.concat([
    prices("2024-01-01", [("A", "EQ", "Y"), ("B", "BE", "Y"), ("C", "EQ", "N"), ("A", "W3", "Y"), ("", "", "Y")]),
    prices("2024-01-02", [("A", "EQ", "Y"), ("C", "EQ", "Y")]),
    prices("2024-01-03", [("A", "EQ", "Y")]),
], ignore_index=True)


def test_only_flagged_shares_of_the_allowed_series_are_members():
    table = flagged_members(DAYS, ["EQ", "BE"])
    assert list(zip(table.date.dt.day, table.symbol)) == [(1, "A"), (1, "B"), (2, "A"), (2, "C"), (3, "A")]


def test_odd_counts_and_changes_are_listed_not_repaired():
    report = summarise(flagged_members(DAYS, ["EQ", "BE"]), pd.DatetimeIndex(DAYS.date.unique()), [2])
    assert report["dates_with_unexpected_count"] == {"2024-01-03": 1}
    assert report["changes"][0] == {"date": "2024-01-02", "added": ["C"], "removed": ["B"]}
    assert report["symbols_ever_members"] == ["A", "B", "C"]


def test_building_needs_the_flag_column(tmp_path):
    folder = tmp_path / "nse" / "daily"
    folder.mkdir(parents=True)
    DAYS.to_parquet(folder / "2024.parquet")
    target, report = build_members(tmp_path, ["EQ", "BE"], [2])
    assert len(pd.read_parquet(target)) == 5 and report["dates"] == 3
    DAYS.drop(columns="index_flag").to_parquet(folder / "2024.parquet")
    with pytest.raises(DatasetError, match="build"):
        build_members(tmp_path, ["EQ", "BE"], [2])
    with pytest.raises(DatasetError, match="build"):
        build_members(tmp_path / "none", ["EQ"], [1])
