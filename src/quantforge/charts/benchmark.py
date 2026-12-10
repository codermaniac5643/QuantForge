# src/quantforge/charts/benchmark.py
"""
The chart benchmark (Nifty 200 price index), kept current from Upstox's public
historical service. Saved as <data_dir>/charts/benchmark.parquet (date; open high low close).

Only new days are fetched, with a few days of overlap. If the overlap disagrees with what
is saved by more than the tolerance, nothing is merged and the reason is raised: the
history may have been revised, and a person should look.
"""

from __future__ import annotations

import io
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import quote

import pandas as pd

from quantforge.backtesting.data.nse import _write_atomic
from quantforge.backtesting.data.store import DatasetError
from quantforge.backtesting.data.upstox import parse_candles, windows
from quantforge.charts.settings import ChartSettings

Getter = Callable[[str], tuple[int, bytes]]


def path(data_dir: Path, settings: ChartSettings) -> Path:
    return data_dir / settings.folder / "benchmark.parquet"


def load(data_dir: Path, settings: ChartSettings) -> pd.DataFrame | None:
    try:
        frame = pd.read_parquet(path(data_dir, settings))
    except (OSError, ValueError):
        return None
    return frame.sort_index() if len(frame) else None


def _fetch(settings: ChartSettings, first: date, last: date, get: Getter) -> pd.DataFrame:
    b = settings.benchmark
    parts = []
    for start, end in windows(first, last, b.years_per_request):
        status, body = get(b.url_template.format(key=quote(b.instrument_key), start=start, end=end))
        if status != 200:
            raise DatasetError(f"the benchmark download failed (HTTP {status})")
        if len(body) > b.max_bytes:
            raise DatasetError("the benchmark response is larger than allowed")
        candles = parse_candles(body)
        if len(candles):
            parts.append(candles.drop(columns="stamp"))
    if not parts:
        return pd.DataFrame(columns=["open", "high", "low", "close"], index=pd.DatetimeIndex([], name="date"))
    frame = pd.concat(parts)
    return frame[~frame.index.duplicated(keep="last")].sort_index()


def refresh(data_dir: Path, settings: ChartSettings, through: date, get: Getter) -> dict:
    """Bring the benchmark up to `through` (the last day of the share data). Returns a summary."""
    saved = load(data_dir, settings)
    b = settings.benchmark
    first = (saved.index[-1].date() - timedelta(days=b.overlap_days)) if saved is not None else date.fromisoformat(b.start)
    if saved is not None and saved.index[-1].date() >= through:
        return {"added": 0, "through": str(saved.index[-1].date())}
    fresh = _fetch(settings, first, through, get)
    fresh = fresh[fresh.index <= pd.Timestamp(through)]
    if saved is not None:
        both = saved.index.intersection(fresh.index)
        if len(both):
            gap = (fresh.loc[both, "close"] / saved.loc[both, "close"] - 1).abs()
            if (gap > b.overlap_tolerance).any():
                worst = gap.idxmax()
                raise DatasetError(f"{b.name}: the overlap disagrees with the saved history on {worst.date()} "
                                   f"({gap.max():.2%}); nothing was merged")
        added = fresh.index.difference(saved.index)
        merged = pd.concat([saved, fresh.loc[added]]).sort_index()
    else:
        added, merged = fresh.index, fresh
    if merged.empty:
        raise DatasetError(f"{b.name}: the service returned no history")
    buffer = io.BytesIO()
    merged.to_parquet(buffer)
    _write_atomic(path(data_dir, settings), buffer.getvalue())
    return {"added": int(len(added)), "through": str(merged.index[-1].date())}
