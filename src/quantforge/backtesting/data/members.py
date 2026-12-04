# src/quantforge/backtesting/data/members.py
"""
Which shares were in the headline index on each date, read from the NSE daily
files: their price rows carry an index-security flag.

The files do not document the flag. It is accepted only as far as it checks
out: the number of flagged shares per date is compared with the sizes the
index can have, and every date that differs is listed, never repaired.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from quantforge.backtesting.data.nse import _write_atomic, root
from quantforge.backtesting.data.store import DatasetError


def flagged_members(prices: pd.DataFrame, series: list[str]) -> pd.DataFrame:
    """(date, symbol, series) of every flagged share."""
    if "index_flag" not in prices.columns:
        raise DatasetError("the price tables hold no index flag: run `data nse build` again")
    rows = prices[(prices.index_flag == "Y") & (prices.symbol != "") & prices.series.isin(series)]
    out = rows[["date", "symbol", "series"]].sort_values(["date", "symbol"], ignore_index=True)
    return out.drop_duplicates(["date", "symbol"], ignore_index=True)


def summarise(members: pd.DataFrame, all_dates: pd.DatetimeIndex, expected: list[int]) -> dict:
    counts = members.groupby("date").size().reindex(all_dates, fill_value=0)
    unexpected = counts[~counts.isin(expected)]
    changes, previous = [], None
    for day, group in members.groupby("date", sort=True):
        names = set(group.symbol)
        if previous is not None and names != previous:
            changes.append({"date": str(day.date()), "added": sorted(names - previous),
                            "removed": sorted(previous - names)})
        previous = names
    return {
        "dates": int(len(all_dates)),
        "symbols_ever_members": sorted(members.symbol.unique().tolist()),
        "dates_with_unexpected_count": {str(d.date()): int(n) for d, n in unexpected.items()},
        "changes": changes,
    }


def build_members(data_dir: Path, series: list[str], expected: list[int]) -> tuple[Path, dict]:
    files = sorted((root(data_dir) / "daily").glob("*.parquet"))
    if not files:
        raise DatasetError("no daily price tables: run `data nse build` first")
    members, dates = [], []
    for path in files:
        prices = pd.read_parquet(path)
        members.append(flagged_members(prices, series))
        dates.append(pd.DatetimeIndex(prices.date.unique()))
    table = pd.concat(members, ignore_index=True)
    all_dates = dates[0].append(dates[1:]).sort_values()
    report = summarise(table, all_dates, expected)
    target = root(data_dir) / "index_members.parquet"
    table.to_parquet(target.with_suffix(".tmp"), index=False)
    target.with_suffix(".tmp").replace(target)
    import json
    _write_atomic(root(data_dir) / "index_members.json", json.dumps(report, indent=1).encode("utf-8"))
    return target, report
