# src/quantforge/backtesting/data/nse.py
"""
NSE daily files (PR zips): a resumable download and a reader.

    <data_dir>/nse/raw/<year>/PR<ddmmyy>.zip   as downloaded, never edited
    <data_dir>/nse/checkpoint.json             what is done, absent or failed
    <data_dir>/nse/daily/<year>.parquet        every row of the daily price files
    <data_dir>/nse/actions/<year>.parquet      corporate action notices, as printed

A download can be stopped at any point and started again. A file is saved only
after it proves to be a complete NSE daily file for the date asked, and is moved
into place in one step. A date that failed is tried again on the next run.

Prices are as traded: nothing here adjusts for splits, bonuses or demergers.
Downloads are untrusted: size is limited and zips are read in memory.
"""

from __future__ import annotations

import csv
import fcntl
import hashlib
import io
import json
import os
import re
import shutil
import time
import zipfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from quantforge.backtesting.data.store import DatasetError

# (url) -> (HTTP status, body). Raises on network failure.
Getter = Callable[[str], tuple[int, bytes]]

_PRICE_COLUMNS = {
    "MKT": "mkt", "SERIES": "series", "SYMBOL": "symbol", "SECURITY": "security",
    "PREV_CL_PR": "prev_close", "OPEN_PRICE": "open", "HIGH_PRICE": "high",
    "LOW_PRICE": "low", "CLOSE_PRICE": "close", "NET_TRDVAL": "value",
    "NET_TRDQTY": "volume", "TRADES": "trades", "IND_SEC": "index_flag",
}
_PRICE_NUMBERS = ["prev_close", "open", "high", "low", "close", "value", "volume", "trades"]
_ACTION_COLUMNS = {
    "SERIES": "series", "SYMBOL": "symbol", "SECURITY": "security",
    "RECORD_DT": "record_date", "EX_DT": "ex_date", "PURPOSE": "purpose",
}
_PARSER_VERSION = "4"           # change when parsing changes, so years are rebuilt
_DATE_FORMATS = ("%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y")   # older files, newer files
_STEM = re.compile(r"^(pd|bc)(\d{6}|\d{8})\.csv$", re.IGNORECASE)


@dataclass(frozen=True)
class NseSettings:
    """From the `nse_bhavcopy` block of config/backtest.json."""

    url_template: str                  # with {ddmmyy}
    delay_seconds: float               # pause between requests
    timeout_seconds: float
    attempts: int                      # per date, in one run
    retry_wait_seconds: float          # doubled after each failed attempt
    max_failed_dates_in_a_row: int     # then the run stops: offline or blocked
    max_absent_weekdays_in_a_row: int  # then the run stops: the address looks wrong
    recheck_absent_days: int           # a recent missing file may not be published yet
    max_bytes: int
    # fail-safes for long unattended runs; off unless configured
    min_free_bytes: int = 0            # stop before the disk gets fuller than this
    max_restarts: int = 0              # automatic restarts after a temporary stop
    restart_wait_seconds: float = 0    # multiplied by the restart number


@dataclass
class DownloadReport:
    downloaded: int = 0
    already_had: int = 0
    absent: int = 0
    failed: dict[str, str] = field(default_factory=dict)
    stopped: str | None = None         # why the run ended early
    last_date: str | None = None
    retryable: bool = False            # would simply trying again later help?

    @property
    def complete(self) -> bool:
        return self.stopped is None and not self.failed


def root(data_dir: Path) -> Path:
    return data_dir / "nse"


def raw_path(data_dir: Path, day: date) -> Path:
    return root(data_dir) / "raw" / str(day.year) / f"PR{day:%d%m%y}.zip"


def _write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".part")
    with open(temporary, "wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(temporary, path)


def load_checkpoint(data_dir: Path) -> dict:
    """The record of progress. A damaged one is set aside: saved files are re-read."""
    path = root(data_dir) / "checkpoint.json"
    empty = {"files": {}, "absent": {}, "failed": {}}
    if not path.is_file():
        return empty
    try:
        stored = json.loads(path.read_text(encoding="utf-8"))
        return {key: dict(stored[key]) for key in empty}
    except (ValueError, KeyError, TypeError):
        os.replace(path, path.with_name("checkpoint.damaged.json"))
        return empty


def _save_checkpoint(data_dir: Path, checkpoint: dict) -> None:
    _write_atomic(root(data_dir) / "checkpoint.json",
                  json.dumps(checkpoint, indent=1, sort_keys=True).encode("utf-8"))


@contextmanager
def _single_run(data_dir: Path) -> Iterator[None]:
    root(data_dir).mkdir(parents=True, exist_ok=True)
    with open(root(data_dir) / ".lock", "w") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise DatasetError("another NSE download or build is already running") from error
        yield


def _member(archive: zipfile.ZipFile, kind: str, day: date, max_bytes: int) -> str | None:
    """The `pd` or `bc` file for this date, whatever its letter case or year width."""
    found = []
    for info in archive.infolist():
        match = _STEM.match(Path(info.filename).name)
        if match and match[1].lower() == kind and match[2] in (f"{day:%d%m%y}", f"{day:%d%m%Y}"):
            found.append(info)
    if not found:
        return None
    if len(found) > 1 or found[0].file_size > max_bytes:
        raise DatasetError(f"{day}: expected one reasonably sized {kind} file")
    return archive.read(found[0]).decode("latin-1")


def check_zip(raw: bytes, day: date, max_bytes: int) -> None:
    """Refuse anything that is not a complete daily file for this date."""
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            if sum(i.file_size for i in archive.infolist()) > 10 * max_bytes:
                raise DatasetError(f"{day}: the zip unpacks to an unreasonable size")
            broken = archive.testzip()
            if broken:
                raise DatasetError(f"{day}: {broken} is damaged")
            if _member(archive, "pd", day, max_bytes) is None:
                raise DatasetError(f"{day}: no price file for this date inside the zip")
    except (zipfile.BadZipFile, EOFError, OSError) as error:
        raise DatasetError(f"{day}: not a complete zip ({error})") from error


def http_getter(settings: NseSettings) -> Getter:
    import httpx

    client = httpx.Client(timeout=settings.timeout_seconds, follow_redirects=True,
                          headers={"User-Agent": "QuantForge research client"})

    def get(url: str) -> tuple[int, bytes]:
        if not url.startswith("https://"):
            raise DatasetError(f"only https sources are allowed: {url}")
        chunks, size = [], 0
        with client.stream("GET", url) as response:
            for chunk in response.iter_bytes():
                size += len(chunk)
                if size > settings.max_bytes:
                    raise DatasetError(f"download is larger than {settings.max_bytes} bytes")
                chunks.append(chunk)
            return response.status_code, b"".join(chunks)

    return get


def _have(data_dir: Path, day: date, checkpoint: dict, settings: NseSettings) -> bool:
    """Is a good copy on disk? Records one the checkpoint does not know about."""
    path = raw_path(data_dir, day)
    if not path.is_file():
        checkpoint["files"].pop(day.isoformat(), None)
        return False
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if checkpoint["files"].get(day.isoformat()) == digest:
        return True
    try:
        if day.isoformat() in checkpoint["files"]:
            raise DatasetError("changed since it was saved")
        check_zip(raw, day, settings.max_bytes)
    except DatasetError:
        os.replace(path, path.with_name(path.name + ".damaged"))
        checkpoint["files"].pop(day.isoformat(), None)
        return False
    checkpoint["files"][day.isoformat()] = digest
    return True


class _Refused(Exception):
    """The server is turning us away; asking again now would not help."""


def _fetch_day(day: date, settings: NseSettings, get: Getter,
               sleep: Callable[[float], None]) -> bytes | None:
    """The file's bytes, or None when the server has no file for the date."""
    url = settings.url_template.format(ddmmyy=f"{day:%d%m%y}")
    wait, problem = settings.retry_wait_seconds, ""
    for attempt in range(settings.attempts):
        if attempt:
            sleep(wait)
            wait *= 2
        try:
            status, body = get(url)
            if status == 404:
                return None
            if status in (401, 403):
                raise _Refused(f"the server refused the request (HTTP {status})")
            if status != 200:
                problem = f"HTTP {status}"
                continue
            check_zip(body, day, settings.max_bytes)
            return body
        except _Refused:
            raise
        except Exception as error:   # network trouble or a bad file: try again
            problem = str(error) or type(error).__name__
    raise DatasetError(problem)


def download(
    data_dir: Path, start: date, end: date, settings: NseSettings, get: Getter,
    today: date, sleep: Callable[[float], None] = time.sleep,
    progress: Callable[[str], None] = lambda message: None,
) -> DownloadReport:
    """
    Fetch every calendar day from start to end that is not yet saved. Weekends are
    asked for too, since the exchange holds some special sessions on them.
    """
    if start > end:
        raise DatasetError(f"start {start} is after end {end}")
    if end >= today:
        raise DatasetError(f"end must be before today ({today}): today's file may be unfinished")
    report = DownloadReport()
    with _single_run(data_dir):
        checkpoint = load_checkpoint(data_dir)
        failed_in_a_row = absent_in_a_row = 0
        day = start
        try:
            while day <= end:
                key = day.isoformat()
                if _have(data_dir, day, checkpoint, settings):
                    report.already_had += 1
                    failed_in_a_row = absent_in_a_row = 0
                elif key in checkpoint["absent"]:
                    report.absent += 1
                elif shutil.disk_usage(root(data_dir)).free < settings.min_free_bytes:
                    report.stopped = f"less than {settings.min_free_bytes / 1e9:.1f} GB of disk space left"
                    break
                else:
                    try:
                        body = _fetch_day(day, settings, get, sleep)
                    except _Refused as error:
                        checkpoint["failed"][key] = report.failed[key] = str(error)
                        report.stopped = f"{error} on {key}"
                        break
                    except DatasetError as error:
                        checkpoint["failed"][key] = report.failed[key] = str(error)
                        failed_in_a_row += 1
                        progress(f"{key} failed: {error}")
                    else:
                        failed_in_a_row = 0
                        checkpoint["failed"].pop(key, None)
                        if body is None:
                            report.absent += 1
                            absent_in_a_row += day.weekday() < 5
                            if (today - day).days > settings.recheck_absent_days:
                                checkpoint["absent"][key] = today.isoformat()
                        else:
                            absent_in_a_row = 0
                            _write_atomic(raw_path(data_dir, day), body)
                            checkpoint["files"][key] = hashlib.sha256(body).hexdigest()
                            report.downloaded += 1
                            progress(f"{key} saved")
                    _save_checkpoint(data_dir, checkpoint)
                    if failed_in_a_row >= settings.max_failed_dates_in_a_row:
                        report.retryable = True
                        report.stopped = (f"{failed_in_a_row} dates in a row failed; "
                                          "check the connection or whether the server is blocking")
                        break
                    if absent_in_a_row >= settings.max_absent_weekdays_in_a_row:
                        report.stopped = (f"no file for {absent_in_a_row} weekdays in a row up to {key}; "
                                          "the address may be wrong or the data may not go back this far")
                        # these may not be real holidays: ask again next time
                        for back in range((day - start).days + 1):
                            earlier = (day - timedelta(days=back))
                            if raw_path(data_dir, earlier).is_file():
                                break
                            checkpoint["absent"].pop(earlier.isoformat(), None)
                        break
                    sleep(settings.delay_seconds)
                report.last_date = key
                day += timedelta(days=1)
        except KeyboardInterrupt:
            report.stopped = "stopped by you"
        finally:
            _save_checkpoint(data_dir, checkpoint)
    if report.failed and report.stopped is None:
        report.retryable = True
    return report


def download_until_done(
    data_dir: Path, start: date, end: date, settings: NseSettings, get: Getter,
    today: date, sleep: Callable[[float], None] = time.sleep,
    progress: Callable[[str], None] = lambda message: None,
) -> DownloadReport:
    """
    `download`, started again after a temporary problem (network down, failed
    dates, a failed write), waiting longer each time. It does not restart when
    the server refuses, the disk is nearly full, the address looks wrong or you
    stop it.
    """
    saved = 0
    failed_before: set[str] | None = None
    for restart in range(settings.max_restarts + 1):
        try:
            report = download(data_dir, start, end, settings, get, today, sleep, progress)
        except OSError as error:
            report = DownloadReport(stopped=f"could not read or write: {error}", retryable=True)
        saved += report.downloaded
        report.downloaded = saved
        if report.complete or not report.retryable or restart == settings.max_restarts:
            return report
        if report.stopped is None:
            # the run reached the end: if the same dates failed again, waiting will not help
            if set(report.failed) == failed_before:
                return report
            failed_before = set(report.failed)
        wait = settings.restart_wait_seconds * (restart + 1)
        progress(f"restart {restart + 1} of {settings.max_restarts} in {wait:.0f}s "
                 f"({report.stopped or f'{len(report.failed)} dates failed'})")
        try:
            sleep(wait)
        except KeyboardInterrupt:
            report.stopped, report.retryable = "stopped by you", False
            return report
    return report


def _join_split_names(text: str) -> str:
    """
    A comma inside a security's name gives a row one field too many. The extra
    fields are joined back into SECURITY; every later column keeps its place.
    """
    rows = list(csv.reader(io.StringIO(text), quoting=csv.QUOTE_NONE))
    header = [c.strip().upper() for c in rows[0]] if rows else []
    if "SECURITY" not in header or all(len(r) <= len(header) for r in rows):
        return text
    at, out = header.index("SECURITY"), io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    for row in rows:
        extra = len(row) - len(header)
        writer.writerow(row[:at] + [" ".join(row[at:at + extra + 1])] + row[at + extra + 1:] if extra > 0 else row)
    return out.getvalue()


def _table(text: str, columns: dict[str, str], what: str) -> pd.DataFrame:
    text = _join_split_names(text)
    frame = pd.read_csv(io.StringIO(text), dtype=str, skipinitialspace=True, keep_default_na=False)
    frame.columns = [c.strip().upper() for c in frame.columns]
    missing = [c for c in columns if c not in frame.columns]
    if missing:
        raise DatasetError(f"{what}: columns missing {missing}; found {list(frame.columns)}")
    frame = frame[list(columns)].rename(columns=columns)
    return frame.apply(lambda column: column.str.strip())


def _dates(text: pd.Series, what: str) -> pd.Series:
    parsed = pd.Series(pd.NaT, index=text.index, dtype="datetime64[ns]")
    for form in _DATE_FORMATS:
        parsed = parsed.fillna(pd.to_datetime(text, format=form, errors="coerce"))
    bad = text[parsed.isna() & (text != "")]
    if len(bad):
        raise DatasetError(f"{what}: unknown date format, e.g. {bad.iloc[0]!r}")
    return parsed


def parse_day(raw: bytes, day: date, max_bytes: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(price rows, corporate action notices) of one daily zip."""
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        prices_text = _member(archive, "pd", day, max_bytes)
        actions_text = _member(archive, "bc", day, max_bytes)
    if prices_text is None:
        raise DatasetError(f"{day}: no price file")
    prices = _table(prices_text, _PRICE_COLUMNS, f"{day} prices")
    for column in _PRICE_NUMBERS:
        text = prices[column]
        numbers = pd.to_numeric(text, errors="coerce")
        bad = text[numbers.isna() & ~text.isin(["", "-"])]
        if len(bad):
            raise DatasetError(f"{day}: {column} holds non-numbers, e.g. {bad.iloc[0]!r}")
        prices[column] = numbers.astype("float64")
    prices = prices[prices["close"].notna()].reset_index(drop=True)   # drops heading rows
    if prices.empty:
        raise DatasetError(f"{day}: the price file has no rows")
    prices.insert(0, "date", pd.Timestamp(day))

    if actions_text is None or not actions_text.strip():
        actions = pd.DataFrame(columns=list(_ACTION_COLUMNS.values()), dtype=str)
    else:
        actions = _table(actions_text, _ACTION_COLUMNS, f"{day} actions")
        actions = actions[actions["symbol"] != ""]
    for column in ("record_date", "ex_date"):
        actions[column] = _dates(actions[column].astype(str), f"{day} {column}")
    actions.insert(0, "file_date", pd.Timestamp(day))
    return prices, actions.reset_index(drop=True)


def price_problems(prices: pd.DataFrame) -> dict[str, int]:
    """Counted and reported, never repaired."""
    stocks = prices[prices["symbol"] != ""]
    traded = stocks[(stocks["open"] > 0) & (stocks["low"] > 0)]
    return {
        "duplicate_rows": int(stocks.duplicated(["date", "mkt", "series", "symbol"]).sum()),
        "price_not_positive": int((stocks["close"] <= 0).sum()),
        "low_or_high_inconsistent": int((
            (traded["low"] > traded[["open", "close"]].min(axis=1))
            | (traded["high"] < traded[["open", "close"]].max(axis=1))).sum()),
    }


def build(
    data_dir: Path, max_bytes: int,
    progress: Callable[[str], None] = lambda message: None,
) -> dict[str, dict]:
    """
    Turn the saved zips into one price and one action table per year. A year whose
    zips have not changed is skipped, so a stopped build carries on where it was.
    """
    summary: dict[str, dict] = {}
    with _single_run(data_dir):
        raw_root = root(data_dir) / "raw"
        for folder in sorted(p for p in raw_root.glob("*") if p.is_dir()):
            year = folder.name
            files = sorted(folder.glob("PR*.zip"))
            contents = {p: p.read_bytes() for p in files}
            inputs = hashlib.sha256((_PARSER_VERSION + "".join(
                f"{p.name}:{hashlib.sha256(b).hexdigest()};" for p, b in contents.items()
            )).encode()).hexdigest()
            record = root(data_dir) / "daily" / f"{year}.json"
            if record.is_file():
                previous = json.loads(record.read_text(encoding="utf-8"))
                if previous.get("inputs") == inputs and not previous.get("unreadable"):
                    summary[year] = {**previous, "skipped": True}
                    continue
            days, actions, unreadable = [], [], {}
            for path, raw in contents.items():
                day = pd.to_datetime(path.stem[2:], format="%d%m%y").date()
                try:
                    price_rows, action_rows = parse_day(raw, day, max_bytes)
                except (DatasetError, ValueError, zipfile.BadZipFile) as error:
                    unreadable[day.isoformat()] = str(error)
                    continue
                days.append(price_rows)
                actions.append(action_rows)
            result = {"inputs": inputs, "days": len(days), "rows": 0,
                      "unreadable": unreadable, "problems": {}}
            if days:
                prices = pd.concat(days, ignore_index=True).sort_values(
                    ["date", "symbol", "series"], kind="stable", ignore_index=True)
                notices = pd.concat(actions, ignore_index=True)
                for name, frame in (("daily", prices), ("actions", notices)):
                    buffer = io.BytesIO()
                    frame.to_parquet(buffer, index=False)
                    _write_atomic(root(data_dir) / name / f"{year}.parquet", buffer.getvalue())
                result.update(rows=len(prices), problems=price_problems(prices))
            _write_atomic(record, json.dumps(result, indent=1).encode("utf-8"))
            summary[year] = result
            progress(f"{year}: {result['days']} days, {result['rows']} rows")
    return summary
