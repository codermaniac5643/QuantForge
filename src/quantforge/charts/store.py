# src/quantforge/charts/store.py
"""
Daily bars for charts, on the same adjusted prices the engine trades on.

    <data_dir>/charts/bars.parquet     one row per share and day, sorted by share
    <data_dir>/charts/manifest.json    shares, their dates, and what the adjustment did

Which shares: every share that was among the N most traded (by average traded value
over the last few months) at any review month since 2010, every share ever on an F&O
list, and every share a paper account has held. That covers anything the strategies
could buy. Prices are split/bonus adjusted by QuantForge's own adjustment (the one the
backtests use); volume is scaled the other way, so a split leaves the volume bars level.
Raw prices are kept beside them: a paper fill happened at a raw price.
"""

from __future__ import annotations

import io
import json
import time
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from quantforge.backtesting import ranking_run as rr
from quantforge.backtesting.data import adjust, nse
from quantforge.backtesting.data.nse import _write_atomic
from quantforge.backtesting.data.store import DatasetError
from quantforge.charts.settings import ChartSettings

_COLUMNS = ["date", "symbol", "open", "high", "low", "close", "volume", "raw_close", "factor", "security"]


def folder(data_dir: Path, settings: ChartSettings) -> Path:
    return data_dir / settings.folder


def select_universe(panel: pd.DataFrame, settings: ChartSettings) -> set[str]:
    """`panel`: date, symbol, value (traded value). The most traded at each review month-end."""
    u = settings.universe
    frame = panel.assign(month=panel.date.dt.to_period("M"))
    monthly = frame.groupby(["month", "symbol"]).value.mean().unstack()
    rolling = monthly.rolling(u.window_months, min_periods=1).mean()
    chosen: set[str] = set()
    for month in rolling.index:
        if month.month in u.review_months:
            chosen |= set(rolling.loc[month].dropna().nlargest(u.top_traded).index)
    return chosen


def held_symbols(accounts_dir: Path) -> set[str]:
    found: set[str] = set()
    for ledger in sorted(accounts_dir.glob("*/ledger.json")) if accounts_dir.is_dir() else []:
        try:
            data = json.loads(ledger.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        found |= {str(f["asset"]) for f in data.get("fills", []) if isinstance(f, dict) and "asset" in f}
    return found


def to_bars(table: pd.DataFrame) -> pd.DataFrame:
    """The adjusted table (engine format) -> the chart store's columns, sorted by share then date."""
    factor = table["factor"].astype(float)
    out = pd.DataFrame({
        "date": pd.to_datetime(table["date"]), "symbol": table["symbol"].astype(str),
        "open": table["open"].astype(float), "high": table["high"].astype(float),
        "low": table["low"].astype(float), "close": table["close"].astype(float),
        "volume": table["volume"].astype(float) / factor.where(factor > 0),
        "raw_close": table["raw_close"].astype(float), "factor": factor,
        "security": table["security"].astype(str) if "security" in table else "",
    })
    return out.sort_values(["symbol", "date"], kind="stable").reset_index(drop=True)


def write(bars: pd.DataFrame, target: Path, row_group_rows: int) -> None:
    buffer = io.BytesIO()
    pq.write_table(pa.Table.from_pandas(bars[_COLUMNS], preserve_index=False), buffer,
                   row_group_size=row_group_rows, compression="zstd")
    _write_atomic(target, buffer.getvalue())


def manifest_for(bars: pd.DataFrame, extra: dict) -> dict:
    grouped = bars.groupby("symbol")
    symbols = {s: {"first": str(g.date.iloc[0].date()), "last": str(g.date.iloc[-1].date()), "rows": int(len(g)),
                   "name": str(g.security.iloc[-1])} for s, g in grouped}
    return {"built_at": datetime.now(timezone.utc).isoformat(), "through": str(bars.date.max().date()),
            "symbols": symbols, **extra}


def build(data_dir: Path, settings: ChartSettings, adjust_settings: adjust.AdjustSettings,
          accounts_dir: Path, progress: Callable[[str], None] = lambda m: None) -> dict:
    started = time.monotonic()
    symbol_bytes, securities = rr._symbol_changes(data_dir)
    changes = adjust.parse_symbol_changes(symbol_bytes)
    progress("reading traded values")
    panel = rr.load_panel(data_dir, list(adjust_settings.series), changes)
    chosen = select_universe(panel, settings)
    counts = {"most_traded": len(chosen)}
    if settings.universe.include_fno:
        path = nse.root(data_dir) / "fno" / "members.parquet"
        if path.is_file():
            fno = pd.read_parquet(path)
            fno_now = set(adjust.current_symbols(fno.symbol, fno.date, changes))
            counts["fno"] = len(fno_now)
            chosen |= fno_now
    held = held_symbols(accounts_dir)
    counts["held_by_accounts"] = len(held)
    chosen |= held
    progress(f"{len(chosen)} shares; adjusting prices")
    target, report = adjust.build_adjusted(data_dir, adjust_settings, symbol_bytes, securities,
                                           chosen=chosen, name="charts")
    try:
        bars = to_bars(pd.read_parquet(target))
    finally:
        for leftover in (target, target.with_name("charts_dividends.parquet")):
            leftover.unlink(missing_ok=True)       # the chart store below replaces them
    if bars.empty:
        raise DatasetError("no chart bars were built")
    out = folder(data_dir, settings)
    write(bars, out / "bars.parquet", settings.row_group_rows)
    summary = {k: len(v) for k, v in report.items() if isinstance(v, list)}
    manifest = manifest_for(bars, {"universe": counts, "adjustment": summary,
                                   "missing": sorted(held - set(bars.symbol))})
    _write_atomic(out / "manifest.json", json.dumps(manifest, indent=1).encode("utf-8"))
    report_file = target.with_name("charts_report.json")
    if report_file.is_file():
        report_file.replace(out / "adjustment_report.json")
    progress(f"chart bars: {len(manifest['symbols'])} shares through {manifest['through']} "
             f"({time.monotonic() - started:.0f}s)")
    return manifest


# ── Reading ──────────────────────────────────────────────────────────────────

class ChartStore:
    """Read side. Reloads the manifest when the files change; caches recent shares."""

    def __init__(self, data_dir: Path, settings: ChartSettings, cache_size: int = 64) -> None:
        self._dir = folder(data_dir, settings)
        self._cache: dict[str, pd.DataFrame] = {}
        self._cache_size = cache_size
        self._stamp: float | None = None
        self._manifest: dict = {}

    def _refresh(self) -> None:
        try:
            stamp = (self._dir / "bars.parquet").stat().st_mtime
        except OSError:
            self._manifest, self._cache, self._stamp = {}, {}, None
            return
        if stamp != self._stamp:
            try:
                self._manifest = json.loads((self._dir / "manifest.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                self._manifest = {}
            self._cache, self._stamp = {}, stamp

    def manifest(self) -> dict:
        self._refresh()
        return self._manifest

    def symbols(self) -> dict[str, dict]:
        return self.manifest().get("symbols", {})

    def bars(self, symbol: str) -> pd.DataFrame | None:
        """Index Date; Open High Low Close Volume (adjusted), RawClose, Factor. None if unknown."""
        if symbol not in self.symbols():
            return None
        if symbol in self._cache:
            return self._cache[symbol]
        table = pq.read_table(self._dir / "bars.parquet", filters=[("symbol", "==", symbol)],
                              columns=["date", "open", "high", "low", "close", "volume", "raw_close", "factor"])
        frame = table.to_pandas().rename(columns={
            "date": "Date", "open": "Open", "high": "High", "low": "Low", "close": "Close", "volume": "Volume",
            "raw_close": "RawClose", "factor": "Factor"}).set_index("Date").sort_index()
        if len(self._cache) >= self._cache_size:
            self._cache.pop(next(iter(self._cache)))
        self._cache[symbol] = frame
        return frame
