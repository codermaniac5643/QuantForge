# src/quantforge/backtesting/data/fno.py
"""
Which stocks had futures on each review date, from NSE's daily F&O files.

    <data_dir>/nse/fno/raw/<yyyy-mm-dd>.zip   as downloaded, never edited
    <data_dir>/nse/fno/members.parquet        one row per review date and symbol
    <data_dir>/nse/fno/report.json            counts, and dates still missing

Only the review dates are fetched: the last trading day of each review month,
read from the built daily price tables. A run can be stopped at any point and
started again. A file is saved only after every row in it carries the date asked.
Downloads are untrusted: size is limited and zips are read in memory.
"""

from __future__ import annotations

import csv
import io
import json
import shutil
import time
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

import pandas as pd

from quantforge.backtesting.data import nse
from quantforge.backtesting.data.store import DatasetError

# the two layouts NSE has used: (date column, its format, kind column, stock future, symbol column)
_LAYOUTS = (
    ("TIMESTAMP", "%d-%b-%Y", "INSTRUMENT", "FUTSTK", "SYMBOL"),
    ("TradDt", "%Y-%m-%d", "FinInstrmTp", "STF", "TckrSymb"),
)


@dataclass(frozen=True)
class FnoSettings:
    """From the `nse_fno` block of config/backtest.json."""

    url_templates: list[str]   # tried in order; {yyyy} {MON} {ddMONyyyy} {yyyymmdd}
    start: str
    review_months: list[int]


def review_dates(
    data_dir: Path, settings: FnoSettings,
    last_day_of: Callable[[pd.Period], pd.Timestamp | None] | None = None,
) -> list[date]:
    """
    The last trading day of each finished review month, from the daily tables. The
    newest month counts when the trading calendar says its last day is the newest day.
    """
    files = sorted((nse.root(data_dir) / "daily").glob("*.parquet"))
    if not files:
        raise DatasetError("no daily price tables: run `data nse build` first")
    days = pd.concat([pd.read_parquet(f, columns=["date"]) for f in files])["date"]
    days = pd.Series(pd.to_datetime(days.unique())).sort_values()
    last = days.groupby(days.dt.to_period("M")).max()
    start, newest = pd.Timestamp(settings.start), days.iloc[-1]
    return [
        day.date() for month, day in last.items()
        if month.month in settings.review_months and day >= start
        and (newest.to_period("M") > month           # the month has finished
             or (last_day_of is not None and last_day_of(month) == day == newest))
    ]


def raw_path(data_dir: Path, day: date) -> Path:
    return nse.root(data_dir) / "fno" / "raw" / f"{day.isoformat()}.zip"


def parse(raw: bytes, day: date, max_bytes: int) -> list[str]:
    """The symbols with stock futures on this date. Refuses a file for any other date."""
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            members = [i for i in archive.infolist() if i.filename.lower().endswith(".csv")]
            if len(members) != 1 or members[0].file_size > 10 * max_bytes:
                raise DatasetError(f"{day}: expected one reasonably sized csv file")
            text = archive.read(members[0]).decode("latin-1")
    except (zipfile.BadZipFile, EOFError, OSError) as error:
        raise DatasetError(f"{day}: not a complete zip ({error})") from error
    reader = csv.DictReader(io.StringIO(text))
    columns = set(reader.fieldnames or [])
    for date_column, date_format, kind_column, future, symbol_column in _LAYOUTS:
        if {date_column, kind_column, symbol_column} <= columns:
            break
    else:
        raise DatasetError(f"{day}: unknown columns {sorted(columns)[:8]}")
    symbols, stamps = set(), set()
    for row in reader:
        stamps.add((row[date_column] or "").strip())
        if (row[kind_column] or "").strip() == future:
            symbols.add((row[symbol_column] or "").strip())
    try:
        found = {datetime.strptime(s, date_format).date() for s in stamps}
    except ValueError as error:
        raise DatasetError(f"{day}: unreadable trade date ({error})") from error
    if found != {day}:
        raise DatasetError(f"{day}: the file holds {sorted(str(d) for d in found)[:3]}")
    symbols.discard("")
    if not symbols:
        raise DatasetError(f"{day}: no stock futures in the file")
    return sorted(symbols)


class _Refused(DatasetError):
    pass


def _fetch(day: date, settings: FnoSettings, limits: nse.NseSettings,
           get: nse.Getter, sleep: Callable[[float], None]) -> bytes:
    month = day.strftime("%b").upper()
    problems = []
    for template in settings.url_templates:
        url = template.format(yyyy=day.year, MON=month, ddMONyyyy=f"{day:%d}{month}{day.year}",
                              yyyymmdd=f"{day:%Y%m%d}")
        wait, problem = limits.retry_wait_seconds, ""
        for attempt in range(limits.attempts):
            if attempt:
                sleep(wait)
                wait *= 2
            try:
                status, body = get(url)
                if status in (401, 403):
                    raise _Refused(f"the server refused the request (HTTP {status})")
                if status == 404:
                    problem = "not found"
                    break                       # try the next address
                if status != 200:
                    problem = f"HTTP {status}"
                    continue
                parse(body, day, limits.max_bytes)
                return body
            except _Refused:
                raise
            except Exception as error:          # network trouble or a bad file
                problem = str(error) or type(error).__name__
        problems.append(problem)
        sleep(limits.delay_seconds)
    raise DatasetError("; ".join(problems))


def fetch(
    data_dir: Path, settings: FnoSettings, limits: nse.NseSettings, get: nse.Getter,
    sleep: Callable[[float], None] = time.sleep,
    progress: Callable[[str], None] = lambda message: None,
    last_day_of: Callable[[pd.Period], pd.Timestamp | None] | None = None,
) -> dict:
    """
    Fetch every review date not yet saved, then rebuild the members table from the
    saved files. Failed dates are retried, up to the configured number of restarts,
    unless a whole pass changes nothing. Safe to run again.
    """
    dates = review_dates(data_dir, settings, last_day_of)
    failed: dict[str, str] = {}
    stopped = None
    with nse._single_run(data_dir):
        symbols: dict[date, list[str]] = {}
        for restart in range(limits.max_restarts + 1):
            before, failed = set(failed), {}
            try:
                for day in dates:
                    if day in symbols:
                        continue
                    path = raw_path(data_dir, day)
                    if path.is_file():
                        try:
                            symbols[day] = parse(path.read_bytes(), day, limits.max_bytes)
                            continue
                        except DatasetError:
                            path.replace(path.with_name(path.name + ".damaged"))
                    if shutil.disk_usage(nse.root(data_dir)).free < limits.min_free_bytes:
                        stopped = "not enough disk space left"
                        break
                    try:
                        body = _fetch(day, settings, limits, get, sleep)
                    except _Refused as error:
                        failed[day.isoformat()] = str(error)
                        stopped = f"{error} on {day}"
                        break
                    except DatasetError as error:
                        failed[day.isoformat()] = str(error)
                        progress(f"{day} failed: {error}")
                    else:
                        nse._write_atomic(path, body)
                        symbols[day] = parse(body, day, limits.max_bytes)
                        progress(f"{day} saved, {len(symbols[day])} stocks")
                    sleep(limits.delay_seconds)
            except KeyboardInterrupt:
                stopped = "stopped by you"
            if stopped or not failed or set(failed) == before or restart == limits.max_restarts:
                break
            wait = limits.restart_wait_seconds * (restart + 1)
            progress(f"restarting in {wait:.0f}s for {len(failed)} failed dates")
            sleep(wait)
        report = {
            "review_dates": len(dates),
            "saved": len(symbols),
            "missing": [d.isoformat() for d in dates if d not in symbols],
            "failed": failed,
            "stopped": stopped,
            "stocks_per_date": {d.isoformat(): len(s) for d, s in sorted(symbols.items())},
        }
        folder = nse.root(data_dir) / "fno"
        if symbols:
            table = pd.DataFrame(
                [(pd.Timestamp(d), s) for d, found in sorted(symbols.items()) for s in found],
                columns=["date", "symbol"])
            buffer = io.BytesIO()
            table.to_parquet(buffer, index=False)
            nse._write_atomic(folder / "members.parquet", buffer.getvalue())
        nse._write_atomic(folder / "report.json", json.dumps(report, indent=1).encode("utf-8"))
    return report
