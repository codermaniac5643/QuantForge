# src/quantforge/backtesting/data/niftyindices.py
"""
Total-return index history from NSE Indices (niftyindices.com), one year per
request. Each answer is saved as it arrives, so a stopped fetch carries on when
run again with the same end date. Responses are untrusted: only the index name,
dates and numbers are read. A refusal stops the fetch; it is not worked around.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd

from quantforge.backtesting.data.nse import _write_atomic
from quantforge.backtesting.data.store import DatasetError, DatasetInfo, Manifest, write_dataset
from quantforge.backtesting.data.upstox import windows

# (url, JSON body) -> (HTTP status, response bytes)
Poster = Callable[[str, bytes], tuple[int, bytes]]


def request_body(index: str, first: date, last: date) -> bytes:
    inner = (f"{{'name':'{index}','startDate':'{first:%d-%b-%Y}',"
             f"'endDate':'{last:%d-%b-%Y}','indexName':'{index}'}}")
    return json.dumps({"cinfo": inner}).encode("utf-8")


def parse_total_return(body: bytes, index: str, first: date, last: date) -> pd.Series:
    try:
        rows = json.loads(body)
        if isinstance(rows, dict):
            rows = json.loads(rows["d"])
        out = {}
        for row in rows:
            if str(row["Index Name"]).strip().upper() != index.upper():
                raise DatasetError(f"answer is for {row['Index Name']!r}, not {index!r}")
            day = pd.to_datetime(row["Date"], format="%d %b %Y")
            value = float(str(row["TotalReturnsIndex"]).replace(",", ""))
            if day in out and out[day] != value:
                raise DatasetError(f"{day.date()} is given twice with different values")
            if not first <= day.date() <= last:
                raise DatasetError(f"{day.date()} is outside the range asked for")
            out[day] = value
    except (ValueError, KeyError, TypeError) as error:
        if isinstance(error, DatasetError):
            raise
        raise DatasetError(f"unreadable response: {error}") from error
    return pd.Series(out, dtype=float).sort_index()


def http_poster(timeout: float, max_bytes: int) -> Poster:
    import httpx

    client = httpx.Client(timeout=timeout, headers={
        "User-Agent": "QuantForge research client", "Accept": "application/json",
        "Content-Type": "application/json; charset=UTF-8", "X-Requested-With": "XMLHttpRequest"})

    def post(url: str, body: bytes) -> tuple[int, bytes]:
        if not url.startswith("https://"):
            raise DatasetError(f"only https sources are allowed: {url}")
        response = client.post(url, content=body)
        if len(response.content) > max_bytes:
            raise DatasetError(f"response is larger than {max_bytes} bytes")
        return response.status_code, response.content

    return post


def fetch_total_return(
    name: str, settings: dict, data_dir: Path, end: date, post: Poster,
    sleep: Callable[[float], None] = time.sleep, now: datetime | None = None,
    progress: Callable[[str], None] = lambda message: None,
) -> Manifest:
    if name not in settings["indices"]:
        raise DatasetError(f"unknown index {name!r}; configured: {', '.join(settings['indices'])}")
    index = settings["indices"][name]
    now = now or datetime.now(timezone.utc)
    parts, raw = [], {}
    for first, last in windows(date.fromisoformat(settings["start"]), end, 1):
        cache = data_dir / "niftyindices" / "cache" / f"{name}_tri_{first}_{last}.json"
        if cache.is_file():
            body = cache.read_bytes()
        else:
            problem = ""
            for attempt in range(settings["attempts"]):
                sleep(settings["delay_seconds"] if not attempt else settings["retry_wait_seconds"] * attempt)
                try:
                    status, body = post(settings["url"], request_body(index, first, last))
                except Exception as error:   # network trouble: try again
                    problem = str(error) or type(error).__name__
                    continue
                if status in (401, 403):
                    raise DatasetError(f"the server refused the request (HTTP {status}); not retried")
                try:
                    if status != 200:
                        raise DatasetError(f"HTTP {status}")
                    found = parse_total_return(body, index, first, last)
                    if found.empty:
                        raise DatasetError("no rows")
                except DatasetError as error:
                    problem = str(error)
                    continue
                _write_atomic(cache, body)
                break
            else:
                raise DatasetError(f"{name} {first} to {last}: {problem}. Run the same command again to carry on.")
        series = parse_total_return(body, index, first, last)
        parts.append(series)
        raw[cache.name] = body.decode("utf-8")
        progress(f"{first.year}: {len(series)} days")
    series = pd.concat(parts)
    frame = series.to_frame(name).rename_axis("date")
    info = DatasetInfo(
        source="NSE Indices (niftyindices.com)", url=settings["url"],
        description=f"{index} total returns index, daily: dividends reinvested.",
        frequency="1d", kind="levels", adjustment="total_return", survivorship="not_applicable")
    return write_dataset(data_dir, f"{name}_total_return_{now:%Y%m%d}", info, frame,
                         json.dumps(raw, sort_keys=True).encode("utf-8"), now.isoformat())
