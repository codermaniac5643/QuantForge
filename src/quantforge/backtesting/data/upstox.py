# src/quantforge/backtesting/data/upstox.py
"""
Daily index history from Upstox's public historical-candle service.

A group of indices from config/backtest.json becomes three snapshots (close,
open, low) with one column per index. Each response is saved as it arrives, so a
stopped fetch carries on when run again with the same dates. Values are stored as
received; oddities are counted, not repaired. The service sometimes returns one
date twice: if the two agree within the configured tolerance the later-stamped
row is kept, otherwise the date is left missing. Responses are untrusted: only
dates and numbers are read.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

import pandas as pd

from quantforge.backtesting.data.nse import _write_atomic
from quantforge.backtesting.data.prepare import align
from quantforge.backtesting.data.store import DatasetError, DatasetInfo, Manifest, write_dataset

_FIELDS = ("date", "open", "high", "low", "close")


def windows(start: date, end: date, years: int) -> list[tuple[date, date]]:
    """Consecutive ranges no longer than the service accepts in one request."""
    out = []
    while start <= end:
        following = date(start.year + years, 1, 1)
        out.append((start, min(end, following - timedelta(days=1))))
        start = following
    return out


def parse_candles(body: bytes) -> pd.DataFrame:
    try:
        answer = json.loads(body)
        if answer["status"] != "success":
            raise DatasetError(f"service error: {answer.get('errors')}")
        rows = [[str(c[0])[:10], *(float(v) for v in c[1:5]), str(c[0])] for c in answer["data"]["candles"]]
    except (ValueError, KeyError, TypeError, IndexError) as error:
        raise DatasetError(f"unreadable response: {error}") from error
    frame = pd.DataFrame(rows, columns=[*_FIELDS, "stamp"])
    frame["date"] = pd.to_datetime(frame["date"], format="%Y-%m-%d")
    return frame.sort_values(["date", "stamp"], kind="stable").set_index("date")


def settle_repeats(frame: pd.DataFrame, tolerance: float) -> tuple[pd.DataFrame, int, list[str]]:
    """(one row per date, repeated dates that agreed, dates left missing as they disagreed)."""
    frame = frame.drop(columns="stamp")
    repeated = frame[frame.index.duplicated(keep=False)]
    single = frame[~frame.index.duplicated(keep="last")].copy()
    if repeated.empty:
        return single, 0, []
    grouped = repeated.groupby(level=0)
    spread = ((grouped.max() - grouped.min()) / grouped.min().abs()).max(axis=1)
    disputed = spread.index[~(spread <= tolerance)]
    single.loc[disputed] = float("nan")
    return single, len(spread) - len(disputed), [str(d.date()) for d in disputed]


def _response(url: str, cache: Path, settings: dict, get: Callable[[str], tuple[int, bytes]],
              sleep: Callable[[float], None]) -> bytes:
    if cache.is_file():
        return cache.read_bytes()
    problem = ""
    for attempt in range(settings["attempts"]):
        sleep(settings["delay_seconds"] if not attempt else settings["retry_wait_seconds"] * attempt)
        try:
            status, body = get(url)
            if status != 200:
                raise DatasetError(f"HTTP {status}: {body[:200]!r}")
            parse_candles(body)
        except Exception as error:   # network trouble or a bad answer: try again
            problem = str(error) or type(error).__name__
            continue
        _write_atomic(cache, body)
        return body
    raise DatasetError(f"{problem} ({url}). Run the same command again to carry on.")


def quality(frames: dict[str, pd.DataFrame]) -> dict[str, dict[str, int]]:
    """Per index: bars whose open or low cannot be right, and repeated dates."""
    found = {}
    for name, f in frames.items():
        counts = {
            "open_or_low_not_positive": int(((f.open <= 0) | (f.low <= 0)).sum()),
            "low_above_open_or_close": int(((f.low > 0) & (f.low > f[["open", "close"]].min(axis=1))).sum()),
            "no_range": int((f[["open", "high", "low"]].eq(f.close, axis=0)).all(axis=1).sum()),
        }
        if any(counts.values()):
            found[name] = counts
    return found


def fetch_indices(
    group: str, settings: dict, data_dir: Path, end: date,
    get: Callable[[str], tuple[int, bytes]], sleep: Callable[[float], None] = time.sleep,
    now: datetime | None = None, progress: Callable[[str], None] = lambda message: None,
) -> tuple[list[Manifest], dict]:
    """Returns the snapshots written and the quality counts."""
    if group not in settings["groups"]:
        raise DatasetError(f"unknown group {group!r}; configured: {', '.join(settings['groups'])}")
    now = now or datetime.now(timezone.utc)
    start = date.fromisoformat(settings["start"])
    frames, raw, repeats = {}, {}, {}
    for name, key in settings["groups"][group].items():
        parts = []
        for first, last in windows(start, end, settings["years_per_request"]):
            url = settings["url_template"].format(key=quote(key), start=first, end=last)
            cache = data_dir / "upstox" / "cache" / f"{name}_{first}_{last}.json"
            body = _response(url, cache, settings, get, sleep)
            raw[cache.name] = body.decode("utf-8")
            parts.append(parse_candles(body))
        frame = pd.concat([p for p in parts if len(p)] or parts[:1])
        if frame.empty:
            raise DatasetError(f"{name}: the service returned no history")
        frame, agreed, disputed = settle_repeats(frame, settings["repeat_tolerance"])
        if agreed or disputed:
            repeats[name] = {"repeated_dates_agreeing": agreed, "dates_left_missing": disputed}
        frames[name] = frame
        progress(f"{name}: {len(frame)} days, {frame.index[0].date()} to {frame.index[-1].date()}")
    bundle = json.dumps(raw, sort_keys=True).encode("utf-8")
    manifests = []
    for column, suffix in (("close", ""), ("open", "_open"), ("low", "_low")):
        table = align([f[[column]].rename(columns={column: n}) for n, f in frames.items()])
        info = DatasetInfo(
            source="Upstox historical candles", url=settings["url_template"],
            description=(f"NSE {group} indices, daily {column}. Price index: dividends not included. "
                         "History before an index's launch may be calculated afterwards."),
            frequency="1d", kind="levels", adjustment="price", survivorship="not_applicable")
        manifests.append(write_dataset(data_dir, f"nse_{group}{suffix}_{now:%Y%m%d}", info,
                                       table, bundle, now.isoformat()))
    found = quality(frames)
    for name, counts in repeats.items():
        found.setdefault(name, {}).update(counts)
    return manifests, found
