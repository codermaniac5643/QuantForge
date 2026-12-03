# src/quantforge/backtesting/data/sources.py
"""
Download and parse public data sources listed in config/backtest.json.

Downloads are untrusted: size is limited, a zip must hold one file which is
read in memory (never extracted), and parsers only read numbers.
"""

from __future__ import annotations

import io
import re
import zipfile
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from quantforge.backtesting.data.store import DatasetError, DatasetInfo, Manifest, write_dataset

MAX_BYTES = 50_000_000
_MISSING = (-99.99, -999.0)
_DATE_ROW = re.compile(r"^\s*(\d{8})\s*,")


def download(url: str) -> bytes:
    import httpx

    if not url.startswith("https://"):
        raise DatasetError(f"only https sources are allowed: {url}")
    chunks, size = [], 0
    with httpx.stream("GET", url, follow_redirects=True, timeout=120,
                      headers={"User-Agent": "QuantForge research client"}) as response:
        response.raise_for_status()
        for chunk in response.iter_bytes():
            size += len(chunk)
            if size > MAX_BYTES:
                raise DatasetError(f"download is larger than {MAX_BYTES} bytes: {url}")
            chunks.append(chunk)
    return b"".join(chunks)


def _single_member(raw: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        members = archive.infolist()
        if len(members) != 1 or members[0].file_size > MAX_BYTES:
            raise DatasetError("expected a zip holding one reasonably sized file")
        return archive.read(members[0]).decode("latin-1")


def parse_french_table(text: str, section: str | None) -> pd.DataFrame:
    """
    One daily table of a Kenneth French CSV, in decimals. `section` is the title
    line above the table; None takes the first table. -99.99 and -999 are missing.
    """
    lines = text.splitlines()
    start = 0
    if section:
        titles = [i for i, line in enumerate(lines) if line.strip() == section]
        if len(titles) != 1:
            raise DatasetError(f"section {section!r} found {len(titles)} times")
        start = titles[0] + 1
    header = next((i for i in range(start, len(lines)) if lines[i].startswith(",")), None)
    if header is None:
        raise DatasetError("no table header found")
    columns = [c.strip() for c in lines[header].split(",")[1:]]
    dates, rows = [], []
    for line in lines[header + 1:]:
        if not _DATE_ROW.match(line):
            break
        cells = [c.strip() for c in line.split(",")]
        if len(cells) != len(columns) + 1:
            raise DatasetError(f"row {cells[0]} has {len(cells) - 1} values, expected {len(columns)}")
        dates.append(cells[0])
        rows.append([float(c) for c in cells[1:]])
    if not rows:
        raise DatasetError("the table has no rows")
    frame = pd.DataFrame(rows, columns=columns,
                         index=pd.DatetimeIndex(pd.to_datetime(dates, format="%Y%m%d"), name="date"))
    return frame.mask(frame.isin(_MISSING)) / 100


def french_returns(raw: bytes, options: dict) -> pd.DataFrame:
    return parse_french_table(_single_member(raw), options.get("section"))


def french_market(raw: bytes, options: dict) -> pd.DataFrame:
    """Total market return: excess return plus the bill rate."""
    table = parse_french_table(_single_member(raw), None)
    return pd.DataFrame({"market": table["Mkt-RF"] + table["RF"]})


def french_bill_rate(raw: bytes, options: dict) -> pd.DataFrame:
    table = parse_french_table(_single_member(raw), None)
    return pd.DataFrame({options["column"]: table["RF"]})


def fred_annual_rate(raw: bytes, options: dict) -> pd.DataFrame:
    """A FRED CSV of an annual rate in percent, optionally with a fixed spread added."""
    table = pd.read_csv(io.BytesIO(raw), na_values=["."])
    series = options["series"]
    if list(table.columns) != ["observation_date", series]:
        raise DatasetError(f"unexpected columns {list(table.columns)}")
    index = pd.DatetimeIndex(pd.to_datetime(table["observation_date"], format="%Y-%m-%d"), name="date")
    percent = pd.to_numeric(table[series]).to_numpy(dtype=np.float64)
    values = (percent + options.get("add_percent_points", 0)) / 100
    return pd.DataFrame({options["column"]: values}, index=index)


PARSERS: dict[str, Callable[[bytes, dict], pd.DataFrame]] = {
    "french_returns": french_returns,
    "french_market": french_market,
    "french_bill_rate": french_bill_rate,
    "fred_annual_rate": fred_annual_rate,
}


def fetch(
    source_key: str, sources: dict, data_dir: Path,
    downloader: Callable[[str], bytes] = download, now: datetime | None = None,
) -> Manifest:
    """Download one configured source into a new dated snapshot."""
    if source_key not in sources:
        raise DatasetError(f"unknown source {source_key!r}; configured: {', '.join(sorted(sources))}")
    spec = sources[source_key]
    parser = PARSERS.get(spec["parser"])
    if parser is None:
        raise DatasetError(f"unknown parser {spec['parser']!r}")
    now = now or datetime.now(timezone.utc)
    raw = downloader(spec["info"]["url"])
    frame = parser(raw, spec.get("options", {}))
    return write_dataset(data_dir, f"{source_key}_{now:%Y%m%d}", DatasetInfo(**spec["info"]),
                         frame, raw, now.isoformat())
