# src/quantforge/backtesting/data/checks.py
"""
Deterministic data checks. Errors refuse the data; warnings are facts a person
should see. Nothing here changes a value.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field

from quantforge.backtesting.contract import StrategyContract, param_value
from quantforge.backtesting.data.store import Manifest

_MONTHLY_GAP_DAYS = 45


class Thresholds(BaseModel):
    """When something is worth a warning (config/backtest.json)."""

    model_config = ConfigDict(extra="forbid")

    stale_run_bars: int = Field(ge=2)
    large_move: float = Field(gt=0)
    max_calendar_gap_days: int = Field(ge=1)


@dataclass
class DataReport:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _longest_run(flags: np.ndarray) -> int:
    best = run = 0
    for flag in flags:
        run = run + 1 if flag else 0
        best = max(best, run)
    return best


def _named(items: list[str], limit: int = 8) -> str:
    return ", ".join(items[:limit]) + (f" and {len(items) - limit} more" if len(items) > limit else "")


def check_data(frame: pd.DataFrame, manifest: Manifest, limits: Thresholds) -> DataReport:
    report = DataReport()
    err, warn = report.errors.append, report.warnings.append

    index = frame.index
    if not isinstance(index, pd.DatetimeIndex):
        err("the index is not a date index")
        return report
    if index.tz is not None:
        err("dates carry a timezone; store plain exchange-local dates")
    if index.has_duplicates:
        err(f"{int(index.duplicated().sum())} duplicate dates")
    if not index.is_monotonic_increasing:
        err("dates are not in order")
    if [str(c) for c in frame.columns] != manifest.columns:
        err("columns differ from the manifest")
    if len(frame) != manifest.rows or not len(frame) \
            or index[0].date().isoformat() != manifest.start \
            or index[-1].date().isoformat() != manifest.end:
        err("rows or date range differ from the manifest")
    if not all(pd.api.types.is_numeric_dtype(t) for t in frame.dtypes):
        err("some columns are not numbers")
    if report.errors:
        return report

    if np.isinf(frame.to_numpy(dtype=float)).any():
        err("infinite values")
    if manifest.kind == "levels" and (frame <= 0).any().any():
        err("zero or negative prices: " + _named([c for c in frame if (frame[c] <= 0).any()]))
    if manifest.kind == "returns" and (frame <= -1).any().any():
        err("returns of -100% or less: " + _named([c for c in frame if (frame[c] <= -1).any()]))

    gap_limit = limits.max_calendar_gap_days if manifest.frequency == "1d" else _MONTHLY_GAP_DAYS
    gaps = index.to_series().diff().dt.days
    if (gaps > gap_limit).any():
        worst = gaps.idxmax()
        warn(f"{int((gaps > gap_limit).sum())} calendar gaps over {gap_limit} days; "
             f"longest {int(gaps.max())} days ending {worst.date()}")

    late, holes, ended, stale, large = [], [], [], [], []
    for name in frame.columns:
        column = frame[name]
        valid = column.notna().to_numpy()
        if not valid.any():
            err(f"{name} has no values")
            continue
        first, last = int(valid.argmax()), len(valid) - 1 - int(valid[::-1].argmax())
        if first:
            late.append(f"{name} from {index[first].date()}")
        if last < len(valid) - 1:
            ended.append(f"{name} until {index[last].date()}")
        inside = ~valid[first:last + 1]
        if inside.any():
            holes.append(f"{name} {int(inside.sum())} (longest {_longest_run(inside)})")
        if manifest.kind == "rate":
            continue
        values = column.iloc[first:last + 1]
        unchanged = values.diff() == 0 if manifest.kind == "levels" else values == 0
        run = _longest_run(unchanged.to_numpy())
        if run >= limits.stale_run_bars:
            stale.append(f"{name} {run}")
        moves = values if manifest.kind == "returns" else values.pct_change(fill_method=None)
        if (moves.abs() > limits.large_move).any():
            large.append(f"{name} {int((moves.abs() > limits.large_move).sum())}")
    for found, text in ((late, "series that start later"), (ended, "series that stop early"),
                        (holes, "missing values inside a series"),
                        (stale, "longest run of unchanged bars"),
                        (large, f"moves over {limits.large_move:.0%} in one bar")):
        if found:
            warn(f"{text}: {_named(found)}")
    return report


def check_against_contract(contract: StrategyContract, manifest: Manifest) -> list[str]:
    """Can this price or return data set serve the contract's universe?"""
    errors = []
    if manifest.kind == "rate":
        return ["a rate series cannot be the traded universe"]
    if manifest.adjustment != contract.data.adjustment:
        errors.append(f"contract needs {contract.data.adjustment} data, this is {manifest.adjustment}")
    if contract.bar == "1d" and manifest.frequency != "1d":
        errors.append("contract trades daily bars, this data is monthly")
    if manifest.kind == "returns" and set(contract.data.fields) != {"close"}:
        errors.append("returns-only data gives a close price and nothing else")
    absent = [a for a in contract.universe.assets or [] if a not in manifest.columns]
    if absent:
        errors.append(f"data has no series named {', '.join(absent)}")
    count = contract.universe.count
    if count is not None and len(manifest.columns) != int(param_value(count)):
        errors.append(f"contract expects {int(param_value(count))} series, "
                      f"data has {len(manifest.columns)}")
    return errors
