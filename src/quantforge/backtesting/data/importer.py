# src/quantforge/backtesting/data/importer.py
"""
Import price files the user downloaded (one CSV per asset) as one snapshot.

The file contents are untrusted: size is limited and only a date column and a
price column are read. Dates are sorted; nothing else is altered or filled.
"""

from __future__ import annotations

import io
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from quantforge.backtesting.data.prepare import align
from quantforge.backtesting.data.sources import MAX_BYTES
from quantforge.backtesting.data.store import DatasetError, DatasetInfo, Manifest, write_dataset


def read_price_csv(
    path: Path, asset: str, date_column: str, price_column: str, date_format: str,
    adjust: tuple[str, str] | None = None,
) -> pd.DataFrame:
    """`adjust` is (adjusted close, raw close): the price is scaled by their ratio."""
    if path.stat().st_size > MAX_BYTES:
        raise DatasetError(f"{path.name} is larger than {MAX_BYTES} bytes")
    table = pd.read_csv(io.BytesIO(path.read_bytes()))
    missing = [c for c in (date_column, price_column, *(adjust or ())) if c not in table.columns]
    if missing:
        raise DatasetError(f"{path.name}: no column {missing}; it has {list(table.columns)}")
    try:
        dates = pd.to_datetime(table[date_column], format=date_format)
        prices = pd.to_numeric(table[price_column])
        if adjust:
            prices = prices * pd.to_numeric(table[adjust[0]]) / pd.to_numeric(table[adjust[1]])
    except (ValueError, TypeError) as e:
        raise DatasetError(f"{path.name}: {e}") from e
    index = pd.DatetimeIndex(dates, name="date")
    return pd.DataFrame({asset: prices.to_numpy(float)}, index=index).sort_index()


def import_prices(
    dataset_id: str, files: dict[str, Path], info: DatasetInfo, data_dir: Path,
    date_column: str, price_column: str, date_format: str = "%Y-%m-%d", now: datetime | None = None,
    adjust: tuple[str, str] | None = None,
) -> Manifest:
    frames = [read_price_csv(p, a, date_column, price_column, date_format, adjust)
              for a, p in files.items()]
    for frame in frames:
        if frame.index.has_duplicates:
            raise DatasetError(f"{frame.columns[0]}: the same date appears twice")
    raw = b"".join(p.read_bytes() for p in files.values())
    return write_dataset(data_dir, dataset_id, info, align(frames), raw,
                         (now or datetime.now(timezone.utc)).isoformat())
