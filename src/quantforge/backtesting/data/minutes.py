# src/quantforge/backtesting/data/minutes.py
"""
One-minute bars from Upstox's public historical-candle service.

    <data_dir>/upstox/minute_cache/<name>_<from>_<to>.json   each answer, as received
    <data_dir>/minute/<name>_<date>/data.parquet             one row per minute
    <data_dir>/minute/<name>_<date>/manifest.json            source and file hash
    <data_dir>/minute/<name>_<date>/quality.json             what looks missing or odd

The service gives about a month per request. Each answer is saved as it arrives,
so a stopped fetch carries on when run again with the same end date. Times are
exchange-local. Nothing is filled or repaired: a minute without a bar stays
absent, and a minute reported twice with different figures is left out and
listed. Responses are untrusted: only times and numbers are read.
"""

from __future__ import annotations

import hashlib
import io
import json
import time
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

import pandas as pd

from quantforge.backtesting.data.nse import _write_atomic
from quantforge.backtesting.data.store import DatasetError

_COLUMNS = ["time", "open", "high", "low", "close", "volume"]
_OFFSET = "+05:30"


def months(start: date, end: date) -> list[tuple[date, date]]:
    """Calendar-month ranges covering start to end."""
    out = []
    while start <= end:
        following = date(start.year + start.month // 12, start.month % 12 + 1, 1)
        out.append((start, min(end, following - timedelta(days=1))))
        start = following
    return out


def parse_minutes(body: bytes) -> pd.DataFrame:
    try:
        answer = json.loads(body)
        if answer["status"] != "success":
            raise DatasetError(f"service error: {answer.get('errors')}")
        rows = []
        for candle in answer["data"]["candles"]:
            stamp = str(candle[0])
            if not stamp.endswith(_OFFSET):
                raise DatasetError(f"unexpected time zone in {stamp!r}")
            rows.append([stamp[:19], *(float(v) for v in candle[1:6])])
    except (ValueError, KeyError, TypeError, IndexError) as error:
        raise DatasetError(f"unreadable response: {error}") from error
    frame = pd.DataFrame(rows, columns=_COLUMNS)
    frame["time"] = pd.to_datetime(frame["time"], format="%Y-%m-%dT%H:%M:%S")
    return frame.sort_values("time", kind="stable", ignore_index=True)


def drop_repeats(frame: pd.DataFrame) -> tuple[pd.DataFrame, int, list[str]]:
    """(one row per minute, identical copies removed, minutes left out as their copies differ)."""
    unique = frame.drop_duplicates()
    disputed = unique.time[unique.time.duplicated(keep=False)].drop_duplicates()
    kept = unique[~unique.time.isin(disputed)].reset_index(drop=True)
    return kept, len(frame) - len(unique), [str(t) for t in disputed]


def quality(frame: pd.DataFrame) -> dict:
    """Counted and listed, never repaired. A full day is the most common bar count."""
    day = frame.time.dt.date
    counts = frame.groupby(day).size()
    full = int(counts.mode().max())
    short = counts[counts < full]
    bad_range = ((frame.low > frame[["open", "close"]].min(axis=1))
                 | (frame.high < frame[["open", "close"]].max(axis=1)))
    return {
        "days": int(len(counts)),
        "full_day_bars": full,
        "days_with_fewer_bars": {str(d): int(n) for d, n in short.items()},
        "days_with_more_bars": {str(d): int(n) for d, n in counts[counts > full].items()},
        "bars_without_volume": int((frame.volume <= 0).sum()),
        "price_not_positive": int((frame[["open", "high", "low", "close"]] <= 0).any(axis=1).sum()),
        "low_or_high_inconsistent": int(bad_range.sum()),
    }


def fetch_minutes(
    name: str, settings: dict, data_dir: Path, end: date,
    get: Callable[[str], tuple[int, bytes]], sleep: Callable[[float], None] = time.sleep,
    now: datetime | None = None, progress: Callable[[str], None] = lambda message: None,
) -> tuple[Path, dict]:
    """Returns the folder written and its quality report."""
    if name not in settings["instruments"]:
        raise DatasetError(f"unknown instrument {name!r}; configured: {', '.join(settings['instruments'])}")
    now = now or datetime.now(timezone.utc)
    target = data_dir / "minute" / f"{name}_{now:%Y%m%d}"
    if (target / "manifest.json").exists():
        raise DatasetError(f"{target.name} already exists; snapshots are never overwritten")
    start = date.fromisoformat(settings["start"])
    if start > end:
        raise DatasetError(f"start {start} is after end {end}")
    key = settings["instruments"][name]
    parts, empty, hashes = [], [], {}
    for first, last in months(start, end):
        url = settings["url_template"].format(key=quote(key), start=first, end=last)
        cache = data_dir / "upstox" / "minute_cache" / f"{name}_{first}_{last}.json"
        if cache.is_file():
            body = cache.read_bytes()
        else:
            problem = ""
            for attempt in range(settings["attempts"]):
                sleep(settings["delay_seconds"] if not attempt else settings["retry_wait_seconds"] * attempt)
                try:
                    status, body = get(url)
                    if status != 200:
                        raise DatasetError(f"HTTP {status}: {body[:200]!r}")
                    rows = parse_minutes(body)
                except Exception as error:   # network trouble or a bad answer: try again
                    problem = str(error) or type(error).__name__
                    continue
                if len(rows):                # an empty month is asked for again next time
                    _write_atomic(cache, body)
                break
            else:
                raise DatasetError(f"{problem} ({url}). Run the same command again to carry on.")
        month = parse_minutes(body)
        inside = month[(month.time.dt.date >= first) & (month.time.dt.date <= last)]
        if inside.empty:
            empty.append(f"{first} to {last}")
        else:
            parts.append(inside)
        hashes[f"{first}_{last}"] = hashlib.sha256(body).hexdigest()
        progress(f"{first:%Y-%m}: {len(inside)} bars")
    if not parts:
        raise DatasetError(f"{name}: the service returned no bars at all")
    frame, copies, disputed = drop_repeats(pd.concat(parts, ignore_index=True))
    report = {"months_without_bars": empty, "identical_copies_removed": copies,
              "minutes_left_out_as_copies_differ": disputed, **quality(frame)}
    buffer = io.BytesIO()
    frame.to_parquet(buffer, index=False)
    manifest = {
        "dataset_id": target.name, "source": "Upstox historical candles", "instrument_key": key,
        "frequency": "1min", "times": "exchange local (IST)", "downloaded_at": now.isoformat(),
        "rows": len(frame), "start": str(frame.time.iloc[0]), "end": str(frame.time.iloc[-1]),
        "data_sha256": hashlib.sha256(buffer.getvalue()).hexdigest(), "response_sha256": hashes,
    }
    _write_atomic(target / "data.parquet", buffer.getvalue())
    _write_atomic(target / "quality.json", json.dumps(report, indent=1).encode("utf-8"))
    _write_atomic(target / "manifest.json", json.dumps(manifest, indent=1).encode("utf-8"))
    return target, report
