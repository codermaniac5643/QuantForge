# src/quantforge/charts/indicators.py
# Copied unchanged (design and maths) from post_analysis/src/post_analysis/indicators.py on 2026-12-10.
# The chart design is FROZEN: tests/charts/test_design_frozen.py pins every value below.
"""Shared chart design + indicator math.

Single source of truth for the MarketSmith-style chart design. It is imported by the matplotlib
renderer (plotter_annotater.py, used for the printable A4 JPG/PDF) and served to the browser app
via ``design_dict()`` so both look the same. No matplotlib/mplfinance imports here: pure pandas/numpy.

The design is FROZEN: change a value here only on purpose, and it changes everywhere.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

# ---------- Colours ----------
UP_COLOR = "#2b3fd6"          # blue up bars / volume
DOWN_COLOR = "#d6249f"        # magenta down bars / volume
BAR_UP_COLOR = UP_COLOR       # price bar colours (same as volume)
BAR_DOWN_COLOR = DOWN_COLOR
NIFTY_COLOR = "#9a9a9a"       # benchmark line (Nifty 50 / BTC)
RS_COLOR = "#1f3fd0"          # relative-strength line
VOLUME_AVG_COLOR = "#e02020"  # 50-bar average volume line
BUY_COLOR = "#00a651"
SELL_COLOR = "#e60000"
GRID_COLOR = "#cfcfcf"
AXIS_COLOR = "#222222"
MUTED_TEXT = "#555555"

# (kind, period, colour)
MARKETSMITH_MAS = [
    ("SMA", 21, "#22c55e"),
    ("EMA", 26, "#e0309a"),
    ("SMA", 55, "#f08a00"),
    ("EMA", 61, "#c8a165"),
    ("SMA", 100, "#e02020"),
]

# ---------- Sizes / layout ----------
OHLC_TICKSIZE = 0.4           # length of the open/close ticks
OHLC_LINEWIDTH = 1.0          # thickness of price bars
VOLUME_BAR_WIDTH = 0.35       # thickness of volume bars (1.0 = touching)
VOLUME_AVG_DAYS = 50
ARROW_SIZE = 8                # buy/sell arrowhead size
A4_LANDSCAPE = (11.69, 8.27)  # inches
SCREEN_SIZE = (19.2, 9.0)

# Benchmark / RS lines are drawn on hidden scales inside these vertical bands of the price panel
BENCH_BAND = (0.72, 0.96)
RS_BAND = (0.04, 0.30)
BENCH_SMOOTH_BARS = 5         # centred rolling mean on the benchmark line
BENCH_LINEWIDTH = 0.8
RS_LINEWIDTH = 1.0

PRICE_MANTISSAS = (1, 1.2, 1.4, 1.6, 1.8, 2, 2.5, 3, 3.5, 4, 4.5, 5, 6, 7, 8, 9)
VOLUME_MANTISSAS = (1, 2, 5)

YEAR_BARS = {"stock": 252, "crypto": 365}   # bars in the "52-week" window


def design_dict() -> dict:
    """The design constants as plain JSON (served to the browser by /api/design)."""
    return {
        "colors": {"up": UP_COLOR, "down": DOWN_COLOR, "benchmark": NIFTY_COLOR, "rs": RS_COLOR,
                   "volumeAvg": VOLUME_AVG_COLOR, "buy": BUY_COLOR, "sell": SELL_COLOR,
                   "grid": GRID_COLOR, "axis": AXIS_COLOR, "mutedText": MUTED_TEXT},
        "movingAverages": [{"kind": k, "period": n, "color": c} for k, n, c in MARKETSMITH_MAS],
        "sizes": {"ohlcTick": OHLC_TICKSIZE, "ohlcLineWidth": OHLC_LINEWIDTH,
                  "volumeBarWidth": VOLUME_BAR_WIDTH, "arrow": ARROW_SIZE,
                  "benchLineWidth": BENCH_LINEWIDTH, "rsLineWidth": RS_LINEWIDTH},
        "volumeAvgDays": VOLUME_AVG_DAYS,
        "bands": {"benchmark": list(BENCH_BAND), "rs": list(RS_BAND)},
        "benchmarkSmoothBars": BENCH_SMOOTH_BARS,
        "priceMantissas": list(PRICE_MANTISSAS),
        "volumeMantissas": list(VOLUME_MANTISSAS),
        "yearBars": YEAR_BARS,
        "paper": {"a4Landscape": list(A4_LANDSCAPE), "screen": list(SCREEN_SIZE)},
    }


# ---------- Indicator math ----------
def moving_average(series: pd.Series, kind: str, period: int, *, warm: bool = False) -> pd.Series:
    """SMA/EMA. warm=False (charts/JPG): values from bar 1. warm=True (app): NaN until `period` bars."""
    if kind == "EMA":
        out = series.ewm(span=period, adjust=False).mean()
        return out.where(series.expanding().count() >= period) if warm else out
    return series.rolling(period, min_periods=period if warm else 1).mean()


def add_marketsmith_indicators(df: pd.DataFrame, *, warm: bool = False) -> pd.DataFrame:
    """Adds SMA21/EMA26/SMA55/EMA61/SMA100 and VolAvg columns, computed on the FULL history."""
    out = df.copy()
    for kind, period, _ in MARKETSMITH_MAS:
        out[f"{kind}{period}"] = moving_average(out["Close"], kind, period, warm=warm)
    out["VolAvg"] = out["Volume"].rolling(VOLUME_AVG_DAYS, min_periods=VOLUME_AVG_DAYS if warm else 1).mean()
    return out


def smooth_benchmark(bench: pd.Series) -> pd.Series:
    return bench.rolling(BENCH_SMOOTH_BARS, center=True, min_periods=1).mean()


def relative_strength(close: pd.Series, bench: pd.Series) -> pd.Series:
    return close / bench


# ---------- Number formatting ----------
def humanize_volume(v: float, market: str = "stock") -> str:
    """Volume label: Cr / L / k for Indian stocks, T / B / M / k for crypto."""
    units = ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "k")) if market == "crypto" \
        else ((1e7, "Cr"), (1e5, "L"), (1e3, "k"))
    for div, suf in units:
        if v >= div:
            return f"{num(v / div, 3)}{suf}"
    return f"{v:g}"


def num(v: float, sig: int = 6) -> str:
    """Plain decimal text (never scientific) with up to `sig` significant digits; handles tiny prices."""
    if v == 0:
        return "0"
    return np.format_float_positional(v, precision=sig, unique=False, fractional=False, trim="-")


def price_text(v: float) -> str:
    """Thousands separators + 2 decimals for normal prices, significant digits for tiny ones."""
    return f"{v:,.2f}" if abs(v) >= 1 else num(v, 4)


def log_ticks(lo: float, hi: float, mantissas=PRICE_MANTISSAS) -> list[float]:
    """'Nice' tick values (1, 1.2, 1.4 ... x 10^k) that fall inside [lo, hi]."""
    ticks = []
    for k in range(math.floor(math.log10(lo)) - 1, math.ceil(math.log10(hi)) + 1):
        for m in mantissas:
            v = round(m * 10 ** k, 14)
            if lo <= v <= hi:
                ticks.append(v)
    return ticks
