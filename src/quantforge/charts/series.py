# src/quantforge/charts/series.py
"""
The JSON the chart page needs for one share: bars, moving averages, volume average,
benchmark band, RS line and the header figures. Ported from post_analysis
(app/series.py); all maths comes from charts.indicators, the frozen design.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quantforge.charts import indicators as ind

TIMEFRAMES = {"D": None, "W": "W-FRI", "M": "ME"}
AGG = {"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"}
GAP_NOTICE = 0.40          # a one-day move bigger than this may be an unadjusted corporate action


def resample(df: pd.DataFrame, tf: str) -> pd.DataFrame:
    rule = TIMEFRAMES[tf]
    if rule is None:
        return df
    return df.resample(rule).agg(AGG).dropna(subset=["Open", "High", "Low", "Close"])


def _clean(values) -> list:
    """NaN/inf -> None so the JSON is valid."""
    arr = np.asarray(values, dtype=float)
    return [None if not np.isfinite(v) else float(v) for v in arr]


def large_moves(daily: pd.DataFrame, threshold: float = GAP_NOTICE) -> list[dict]:
    change = daily["Close"].pct_change()
    hits = change[change.abs() > threshold]
    return [{"date": str(d.date()), "change": float(v)} for d, v in hits.items()]


def build_payload(symbol: str, daily: pd.DataFrame | None, benchmark: pd.Series | None,
                  benchmark_name: str, tf: str = "D", name: str = "") -> dict | None:
    """`daily`: index Date; Open High Low Close Volume (adjusted). `benchmark`: daily close."""
    if daily is None or daily.empty:
        return None
    bars = daily[["Open", "High", "Low", "Close", "Volume"]].dropna(subset=["Open", "High", "Low", "Close"])
    if bars.empty:
        return None
    daily_last = bars.index.max()
    df = ind.add_marketsmith_indicators(resample(bars, tf), warm=True)

    bench_vals = rs_vals = raw_bench = None
    if benchmark is not None and len(benchmark):
        b = benchmark.sort_index()
        if tf != "D":
            b = b.resample(TIMEFRAMES[tf]).last().dropna()
        b = b.reindex(df.index, method="ffill")
        if b.notna().any():
            bench_vals = ind.smooth_benchmark(b)
            rs_vals = ind.relative_strength(df["Close"], b)
            raw_bench = b

    year_bars = ind.YEAR_BARS["stock"] if tf == "D" else {"W": 52, "M": 12}[tf]
    last = float(df["Close"].iloc[-1])
    prev = float(df["Close"].iloc[-2]) if len(df) > 1 else float("nan")
    year = df.iloc[-year_bars:]
    stats = {
        "last": last, "change": last - prev, "changePct": (last / prev - 1) * 100 if prev == prev else None,
        "avgVolume": float(df["VolAvg"].iloc[-1]) if df["VolAvg"].notna().any() else None,
        "offHigh": (last / float(year["High"].max()) - 1) * 100,
        "yearHigh": float(year["High"].max()), "yearLow": float(year["Low"].min()),
    }
    out = {
        "symbol": symbol, "name": name, "market": "stocks", "kind": "stock", "tf": tf, "lastDate": str(daily_last.date()),
        "time": [d.strftime("%Y-%m-%d") for d in df.index],
        "open": _clean(df["Open"]), "high": _clean(df["High"]), "low": _clean(df["Low"]),
        "close": _clean(df["Close"]), "volume": _clean(df["Volume"]), "volAvg": _clean(df["VolAvg"]),
        "ma": {f"{k}{n}": _clean(df[f"{k}{n}"]) for k, n, _ in ind.MARKETSMITH_MAS},
        "benchmark": None, "stats": stats, "largeMoves": large_moves(bars),
    }
    if bench_vals is not None:
        out["benchmark"] = {"name": benchmark_name, "smooth": _clean(bench_vals), "raw": _clean(raw_bench),
                            "rs": _clean(rs_vals)}
    return out
