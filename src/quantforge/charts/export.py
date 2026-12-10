# src/quantforge/charts/export.py
"""
Printable charts: the matplotlib MarketSmith render (A4 landscape by default) with the
paper trades' arrows. Ported from post_analysis/app/export.py; stocks only.

Files are only ever written into the one output folder the caller passes (outputs/charts);
names are built here from known symbols, never taken from the browser.
"""

from __future__ import annotations

import io
import re
import threading
import warnings
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import pandas as pd

from quantforge.charts import indicators as ind
from quantforge.charts import series

_LOCK = threading.Lock()          # matplotlib's pyplot state is not thread-safe
# Long windows (years of daily bars) are intended; mplfinance's "too much data" notice is noise here.
warnings.filterwarnings("ignore", message=r"(?s).*YOU ARE PLOTTING SO MUCH DATA", module="mplfinance")
SIZES = {"a4": ind.A4_LANDSCAPE, "screen": ind.SCREEN_SIZE}
TF_LABEL = {"D": "Daily", "W": "Weekly", "M": "Monthly"}
YEAR = {"D": None, "W": 52, "M": 12}
FORMATS = {"jpg": "image/jpeg", "png": "image/png", "pdf": "application/pdf"}
DEFAULT_BARS = {"D": 520, "W": 200, "M": 60}
MAX_BULK = 100


@dataclass
class Sources:
    """What a render needs: bars by symbol, the benchmark close, and the trades."""
    bars: Callable[[str], "pd.DataFrame | None"]
    benchmark: "pd.Series | None"
    benchmark_name: str
    trades: list[dict]
    known: set[str]


def _snap(day: str, index: pd.DatetimeIndex, tf: str) -> pd.Timestamp | None:
    """Same rule as the screen: daily = that bar (or the last one before); W/M = the bar containing it."""
    d = pd.Timestamp(day)
    if tf == "D":
        i = index.searchsorted(d, side="right") - 1
    else:
        i = index.searchsorted(d, side="left")
        i = i if i < len(index) else -1
    return index[i] if 0 <= i < len(index) else None


def parse_size(text: str) -> tuple[float, float]:
    if text in SIZES:
        return SIZES[text]
    m = re.fullmatch(r"(\d+(?:\.\d+)?)x(\d+(?:\.\d+)?)", text or "")
    if not m or not all(0 < float(v) <= 60 for v in m.groups()):
        raise ValueError("size must be a4, screen or WxH inches")
    return float(m.group(1)), float(m.group(2))


def _check_date(value: str | None) -> str | None:
    if value is None:
        return None
    try:
        return str(pd.Timestamp(value).date())
    except (ValueError, TypeError):
        raise ValueError(f"not a date: {value!r}") from None


def _build_fig(src: Sources, symbol: str, *, tf: str, start: str | None, end: str | None, size: str,
               with_trades: bool):
    """The matplotlib figure for one share. Caller holds _LOCK and closes the figure."""
    from quantforge.charts.plotter import plot_symbol_chart

    if tf not in TF_LABEL:
        raise ValueError("bad timeframe")
    if symbol not in src.known:
        raise LookupError(f"no chart data for {symbol}")
    figsize = parse_size(size)
    start, end = _check_date(start), _check_date(end)
    daily = src.bars(symbol)
    if daily is None or daily.empty:
        raise LookupError(f"no chart data for {symbol}")
    bars = series.resample(daily[["Open", "High", "Low", "Close", "Volume"]]
                           .dropna(subset=["Open", "High", "Low", "Close"]), tf)
    bench = src.benchmark
    if bench is not None and tf != "D":
        bench = bench.sort_index().resample(series.TIMEFRAMES[tf]).last().dropna()
    if start is None:
        start = str(bars.index[-min(DEFAULT_BARS[tf], len(bars))].date())
    buys, sells = [], []
    if with_trades:
        for t in src.trades:
            if t["ticker"] != symbol:
                continue
            for m in t["markers"]:
                snapped = _snap(m["date"], bars.index, tf)
                if snapped is not None:
                    (buys if m["side"] == "buy" else sells).append(snapped)
    marks = pd.DataFrame({"symbol": [symbol], "buy_date": [buys], "sold_date": [sells]})
    return plot_symbol_chart(symbol, bars, marks, start_date=start, end_date=end, chart_style="marketsmith",
                             figsize=figsize, benchmark=bench, benchmark_name=src.benchmark_name,
                             market="stock", timeframe_label=TF_LABEL[tf], year_bars=YEAR[tf])


def _save(fig, target, fmt: str, dpi: int) -> None:
    # PDF keeps the exact page size; images are cropped like the earlier outputs/charts
    fig.savefig(target, format=fmt, dpi=dpi, **({} if fmt == "pdf" else {"bbox_inches": "tight"}))


def render(src: Sources, symbol: str, *, tf: str = "D", start: str | None = None, end: str | None = None,
           size: str = "a4", fmt: str = "pdf", with_trades: bool = True, dpi: int = 200) -> bytes:
    import matplotlib.pyplot as plt

    if fmt not in FORMATS:
        raise ValueError("bad format")
    with _LOCK:
        fig = _build_fig(src, symbol, tf=tf, start=start, end=end, size=size, with_trades=with_trades)
        buffer = io.BytesIO()
        try:
            _save(fig, buffer, fmt, dpi)
        finally:
            plt.close(fig)
    return buffer.getvalue()


def window_start(src: Sources, symbol: str, mode: str, months_before: int) -> str | None:
    """'trade': N months before the share's first paper trade (else the recent window); 'recent': default."""
    if mode != "trade":
        return None
    firsts = [t["first_date"] for t in src.trades if t["ticker"] == symbol]
    return str((pd.Timestamp(min(firsts)) - pd.DateOffset(months=months_before)).date()) if firsts else None


def filename(symbol: str, tf: str, fmt: str) -> str:
    return f"{symbol}_{TF_LABEL[tf].lower()}_{date.today():%Y%m%d}.{fmt}"


def bulk(src: Sources, symbols: list[str], *, tf: str = "D", size: str = "a4", fmt: str = "jpg",
         window: str = "trade", months_before: int = 9, combine_pdf: bool = False,
         dpi: int = 200) -> tuple[bytes, str, str, dict]:
    """Many shares as one ZIP, or one combined PDF. A failing share is reported, never fatal."""
    import matplotlib.pyplot as plt

    if fmt not in FORMATS or tf not in TF_LABEL:
        raise ValueError("bad format or timeframe")
    if not symbols or len(symbols) > MAX_BULK:
        raise ValueError(f"choose between 1 and {MAX_BULK} shares")
    todo = [s for s in dict.fromkeys(symbols) if s in src.known]
    failed = [{"symbol": s, "error": "unknown symbol"} for s in dict.fromkeys(symbols) if s not in src.known]
    done, stamp = [], f"{date.today():%Y%m%d}"
    if combine_pdf and fmt == "pdf":
        from matplotlib.backends.backend_pdf import PdfPages

        buffer = io.BytesIO()
        with _LOCK, PdfPages(buffer) as pdf:
            for s in todo:
                try:
                    fig = _build_fig(src, s, tf=tf, start=window_start(src, s, window, months_before), end=None,
                                     size=size, with_trades=True)
                    try:
                        pdf.savefig(fig)
                        done.append(s)
                    finally:
                        plt.close(fig)
                except (ValueError, LookupError, KeyError, IndexError) as error:
                    failed.append({"symbol": s, "error": str(error)})
        if not done:
            raise LookupError("nothing could be rendered")
        return buffer.getvalue(), f"charts_{tf}_{stamp}.pdf", FORMATS["pdf"], {"saved": done, "failed": failed}
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        for s in todo:
            try:
                z.writestr(f"{s}_chart.{fmt}", render(src, s, tf=tf, start=window_start(src, s, window, months_before),
                                                       size=size, fmt=fmt, dpi=dpi))
                done.append(s)
            except (ValueError, LookupError, KeyError, IndexError) as error:
                failed.append({"symbol": s, "error": str(error)})
    if not done:
        raise LookupError("nothing could be rendered")
    return buffer.getvalue(), f"charts_{tf}_{stamp}.zip", "application/zip", {"saved": done, "failed": failed}


def save_bulk(data: bytes, name: str, out: Path) -> list[str]:
    """Write a bulk result into `out` (ZIP entries are our own `<SYMBOL>_chart.<fmt>` names)."""
    out.mkdir(parents=True, exist_ok=True)
    if not name.endswith(".zip"):
        (out / name).write_bytes(data)
        return [name]
    written = []
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for entry in z.namelist():
            safe = Path(entry).name                     # never a folder from the archive
            (out / safe).write_bytes(z.read(entry))
            written.append(safe)
    return written


def batch(src: Sources, out: Path, *, scope: str = "traded", tf: str = "D", size: str = "a4", fmt: str = "jpg",
          months_before: int = 9, progress: Callable[[str], None] = lambda m: None) -> dict:
    """Every traded share (scope 'traded') or only open positions ('open') into `out`."""
    if scope not in ("traded", "open"):
        raise ValueError("scope must be traded or open")
    pick: dict[str, str] = {}
    for t in src.trades:
        if not t["ticker"] or (scope == "open" and not t["is_open"]):
            continue
        if t["ticker"] not in pick or t["first_date"] < pick[t["ticker"]]:
            pick[t["ticker"]] = t["first_date"]
    out.mkdir(parents=True, exist_ok=True)
    done, failed = [], []
    for symbol, first in sorted(pick.items()):
        start = str((pd.Timestamp(first) - pd.DateOffset(months=months_before)).date())
        try:
            path = out / f"{symbol}_chart.{fmt}"
            path.write_bytes(render(src, symbol, tf=tf, start=start, size=size, fmt=fmt))
            done.append(path.name)
            progress(f"saved {path}")
        except (ValueError, LookupError, KeyError, IndexError) as error:   # one bad share never stops the batch
            failed.append({"symbol": symbol, "error": str(error)})
            progress(f"FAILED {symbol}: {error}")
    return {"folder": str(out), "saved": done, "failed": failed}
