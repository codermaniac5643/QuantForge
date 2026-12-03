# src/quantforge/backtesting/assemble.py
"""
Loads the data an experiment names and shapes it for the strategy and engine.
A data set that fails its checks, or cannot serve the contract, is refused.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from quantforge.backtesting.contract import RiskStop, StrategyContract, param_value
from quantforge.backtesting.data.checks import Thresholds, check_data
from quantforge.backtesting.data.prepare import align, price_index
from quantforge.backtesting.data.store import Dataset, DatasetError, load_dataset
from quantforge.backtesting.experiment import ExperimentConfig

_DAYS_PER_YEAR = 365


@dataclass(frozen=True)
class Assembled:
    fields: dict[str, pd.DataFrame]   # all history up to the end date, for warmup
    frequency: str
    trading: pd.DataFrame             # closes on the bars the engine walks
    lend_rate: pd.Series | None       # decimal return per bar
    borrow_rate: pd.Series | None
    hashes: dict[str, str]
    survivorship_biased: bool
    built_from_returns: bool          # price levels are an index, not share prices
    warnings: list[str]
    opens: pd.DataFrame | None = None  # on the trading bars
    lows: pd.DataFrame | None = None


_ROUNDING = 1e-6


def _intraday(
    contract: StrategyContract, config: ExperimentConfig, data_dir: Path, thresholds: Thresholds,
    trading: pd.DataFrame, frequency: str, kind: str,
) -> tuple[dict[str, pd.DataFrame], dict[str, str]]:
    """Open and low prices on the trading bars, where the experiment names them."""
    touch = any(isinstance(s, RiskStop) and s.touch_risk is not None for s in contract.stops)
    named = {"open": config.open_data, "low": config.low_data}
    if touch and not all(named.values()):
        raise DatasetError("a stop that sells on touch needs open_data and low_data (daily prices)")
    if any(named.values()) and (frequency != "1d" or kind != "levels"):
        raise DatasetError("open and low prices need daily price data, not returns or monthly bars")
    frames, hashes = {}, {}
    for name, dataset_id in named.items():
        if not dataset_id:
            continue
        dataset = load_dataset(data_dir, dataset_id)
        report = check_data(dataset.frame, dataset.manifest, thresholds)
        if report.errors:
            raise DatasetError(f"{dataset_id} is refused: {'; '.join(report.errors)}")
        if dataset.manifest.kind != "levels" or dataset.manifest.adjustment != contract.data.adjustment:
            raise DatasetError(f"{dataset_id}: needs {contract.data.adjustment} prices")
        absent = [c for c in trading.columns if c not in dataset.frame.columns]
        if absent:
            raise DatasetError(f"{dataset_id} has no series named {', '.join(absent)}")
        frames[name] = dataset.frame[list(trading.columns)].reindex(trading.index)
        hashes[dataset_id] = dataset.manifest.data_sha256
    if "low" in frames:
        for other in [trading, *([frames["open"]] if "open" in frames else [])]:
            wrong = (frames["low"] > other * (1 + _ROUNDING)).sum().sum()
            if wrong:
                raise DatasetError(
                    f"the low is above the open or close on {int(wrong)} values: "
                    "are all three adjusted the same way?")
    return frames, hashes


def per_bar_rate(
    dataset: Dataset, column: str, dates: pd.DatetimeIndex, frequency: str, conversion: str | None,
) -> pd.Series:
    """What cash earns on each bar. A bar without a rate stays empty."""
    manifest = dataset.manifest
    series = dataset.frame[column]
    if manifest.rate_basis == "per_bar":
        if manifest.frequency != frequency:
            raise DatasetError(
                f"{manifest.dataset_id} is a {manifest.frequency} per-bar rate, prices are {frequency}")
        return series.reindex(dates)
    if conversion is None:
        raise DatasetError(
            f"{manifest.dataset_id} is an annual rate: the experiment must set rate_conversion")
    if manifest.frequency != "1mo":
        raise DatasetError(f"{manifest.dataset_id}: only monthly annual rates are supported")
    by_month = series.groupby(series.index.to_period("M")).last()
    annual = pd.Series(by_month.reindex(dates.to_period("M")).to_numpy(float), index=dates)
    years = pd.Series(dates, index=dates).diff().dt.days / _DAYS_PER_YEAR
    rate = annual * years if conversion == "simple" else (1 + annual) ** years - 1
    rate.iloc[0] = 0.0     # nothing accrues before the first bar
    return rate


def assemble(
    contract: StrategyContract, config: ExperimentConfig, data_dir: Path, thresholds: Thresholds,
) -> Assembled:
    group = contract.universe.group
    universe_keys = [group] if group else list(contract.universe.assets)
    rate_keys = [n for n in (contract.cash.idle_earns, contract.cash.borrow_pays) if n]
    needed = set(universe_keys) | set(rate_keys)
    if set(config.datasets) != needed:
        raise DatasetError(f"the experiment must name data for exactly: {', '.join(sorted(needed))}")
    if set(contract.data.fields) != {"close"}:
        raise DatasetError("only close prices can be loaded so far")

    loaded: dict[str, Dataset] = {}
    warnings: list[str] = []
    for dataset_id in sorted(set(config.datasets.values())):
        dataset = load_dataset(data_dir, dataset_id)
        report = check_data(dataset.frame, dataset.manifest, thresholds)
        if report.errors:
            raise DatasetError(f"{dataset_id} is refused: {'; '.join(report.errors)}")
        warnings += [f"{dataset_id}: {w}" for w in report.warnings]
        loaded[dataset_id] = dataset

    frames, frequencies, kinds, biased = [], set(), set(), False
    for key in universe_keys:
        dataset = loaded[config.datasets[key]]
        m = dataset.manifest
        if m.kind == "rate" or m.adjustment != contract.data.adjustment:
            raise DatasetError(f"{m.dataset_id}: the contract needs {contract.data.adjustment} prices")
        if group:
            count = contract.universe.count
            if count is not None and len(m.columns) != int(param_value(count)):
                raise DatasetError(f"{m.dataset_id}: the contract expects {int(param_value(count))} series")
            frames.append(dataset.frame)
        else:
            if key not in dataset.frame.columns:
                raise DatasetError(f"{m.dataset_id} has no series named {key}")
            frames.append(dataset.frame[[key]])
        frequencies.add(m.frequency)
        kinds.add(m.kind)
        biased = biased or m.survivorship == "biased"
    if len(frequencies) != 1 or len(kinds) != 1:
        raise DatasetError("all traded series must share one frequency and be all prices or all returns")
    frequency, kind = frequencies.pop(), kinds.pop()

    end = pd.Timestamp(config.end)
    values = align(frames).loc[:end].dropna(how="all")
    close = price_index(values)[0] if kind == "returns" else values
    trading = close.loc[pd.Timestamp(config.start):]
    if len(trading) < 2:
        raise DatasetError("fewer than two bars between the start and end dates")

    rates: dict[str, pd.Series] = {}
    for name in rate_keys:
        dataset = loaded[config.datasets[name]]
        if dataset.manifest.kind != "rate" or name not in dataset.frame.columns:
            raise DatasetError(f"{dataset.manifest.dataset_id} holds no rate named {name}")
        rates[name] = per_bar_rate(dataset, name, trading.index, frequency, config.rate_conversion)

    intraday, intraday_hashes = _intraday(
        contract, config, data_dir, thresholds, trading, frequency, kind)

    return Assembled(
        fields={"close": close}, frequency=frequency, trading=trading,
        lend_rate=rates.get(contract.cash.idle_earns), borrow_rate=rates.get(contract.cash.borrow_pays),
        hashes={d: loaded[d].manifest.data_sha256 for d in loaded} | intraday_hashes,
        opens=intraday.get("open"), lows=intraday.get("low"),
        survivorship_biased=biased, built_from_returns=kind == "returns", warnings=warnings,
    )
