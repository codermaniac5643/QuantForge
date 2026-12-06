# src/quantforge/backtesting/runner.py
"""
One backtest run (Milestone 24): check, load, simulate, measure, write.

Every run is simulated with the paper's own cost assumption and with the cost
profile the user chose. A run that fills at the signal's own close is always
paired with a next-bar-close run. Results are written to a staging folder and
renamed, so a finished folder is complete.
"""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from quantforge.backtesting import ENGINE_VERSION
from quantforge.backtesting.assemble import Assembled, assemble
from quantforge.backtesting.checker import ContractState, check_contract, cited
from quantforge.backtesting.contract import StrategyContract
from quantforge.backtesting.costs import cost_model_from_contract, load_cost_profile
from quantforge.backtesting.data.checks import Thresholds
from quantforge.backtesting.engine import Market, SimulationResult, simulate
from quantforge.backtesting.experiment import (
    BacktestPaths, ExperimentConfig, create_run_folder, run_fingerprint,
)
from quantforge.backtesting.metrics import Convention, activity, performance, round_trips, yearly_returns
from quantforge.backtesting.report import FEW_TRADES, compare, write_report
from quantforge.backtesting.research import guard, record_trial
from quantforge.backtesting.strategy import ContractStrategy

_OPEN_LISTED = 20


class RunError(ValueError):
    """The run may not start."""


@dataclass(frozen=True)
class RunOutcome:
    run_id: str
    folder: Path
    status: str
    fingerprint: str
    metrics: dict


def _convention(app_config: Path, name: str) -> Convention:
    known = json.loads(app_config.read_text(encoding="utf-8")).get("metric_conventions", {})
    if name not in known:
        raise RunError(f"no metric convention named {name!r} (defined: {', '.join(sorted(known)) or 'none'})")
    return Convention.model_validate(known[name])


def _simulate(
    contract: StrategyContract, config: ExperimentConfig, data: Assembled, mode: str, costs,
    fill_last_bar: bool = False,
) -> tuple[SimulationResult, pd.DataFrame]:
    strategy = ContractStrategy(
        contract, data.fields, frequency=data.frequency, trading_dates=data.trading.index,
        assets=list(data.trading.columns), fill_mode=mode, missing_bars=config.missing_bars,
        stop_start=config.stop_start)
    market = Market(data.trading, open=data.opens, low=data.lows,
                    lend_rate=data.lend_rate, borrow_rate=data.borrow_rate)
    result = simulate(market, strategy, fill_mode=mode, costs=costs,
                      starting_capital=config.starting_capital,
                      held_without_price=config.held_without_price,
                      resting_stop=strategy.resting_stop, fill_last_bar=fill_last_bar)
    return result, strategy.exposure


def _checks(
    contract: StrategyContract, data: Assembled, warmup: int | None, main: SimulationResult, figures: dict,
) -> list[str]:
    notes = [f"Warmup: {warmup} bars of {contract.bar}; bars available before the start: "
             f"{int((data.fields['close'].index < data.trading.index[0]).sum())} ({data.frequency})"]
    notes.append(f"First purchase: {main.trades.date.iloc[0].date()}" if len(main.trades) else "No trade was made")
    counts = main.events.event.value_counts().sort_index()
    notes += [f"{name.replace('_', ' ')}: {count} times" for name, count in counts.items()]
    if figures["positions_closed"] < FEW_TRADES:
        notes.append(f"Only {figures['positions_closed']} closed positions: fewer than {FEW_TRADES} say little")
    if len(main.open_positions):
        names = ", ".join(main.open_positions.asset[:_OPEN_LISTED])
        notes.append(f"Open at the end ({len(main.open_positions)}), valued at their last price: {names}")
    if main.status == "RUINED":
        notes.append(f"RUINED on {main.equity.index[-1].date()}: equity gone, the run stopped there")
    return notes + data.warnings


def simulate_contract(
    contract: StrategyContract, config: ExperimentConfig, *, spec: dict, spec_status: str,
    repo_root: Path, paths: BacktestPaths, app_config: Path, fill_last_bar: bool = False,
) -> SimulationResult:
    """One simulation with the chosen costs and the contract's timing. Saves and logs nothing."""
    check = check_contract(contract, spec, spec_status, repo_root)
    if check.state is not ContractState.READY:
        problems = check.errors + check.clarifications + check.missing_capabilities
        raise RunError(f"contract is {check.state.value}: {'; '.join(problems)}")
    thresholds = Thresholds(**json.loads(app_config.read_text(encoding="utf-8"))["checks"])
    data = assemble(contract, config, paths.data_dir, thresholds)
    model = load_cost_profile(app_config, config.cost_profile)
    return _simulate(contract, config, data, config.fill_mode or contract.fill.mode, model, fill_last_bar)[0]


def run_backtest(
    contract: StrategyContract, config: ExperimentConfig, *, spec: dict, spec_status: str,
    repo_root: Path, paths: BacktestPaths, app_config: Path,
) -> RunOutcome:
    if config.contract_id != contract.contract_id:
        raise RunError(f"the experiment is for contract {config.contract_id!r}, not {contract.contract_id!r}")
    check = check_contract(contract, spec, spec_status, repo_root)
    if check.state is not ContractState.READY:
        problems = check.errors + check.clarifications + check.missing_capabilities
        raise RunError(f"contract is {check.state.value}: {'; '.join(problems)}")
    convention = _convention(app_config, config.metric_convention)
    chosen = load_cost_profile(app_config, config.cost_profile)
    guard(repo_root, app_config, contract.model_dump(mode="json"), config.model_dump(mode="json"),
          chosen.model_dump())
    paper = cost_model_from_contract(contract.costs)
    thresholds = Thresholds(**json.loads(app_config.read_text(encoding="utf-8"))["checks"])
    data = assemble(contract, config, paths.data_dir, thresholds)
    if chosen.model == "per_share" and data.built_from_returns:
        raise RunError("per-share costs mean nothing on price indexes built from returns")

    settings = {"cost_profile": chosen.model_dump(), "metric_convention": convention.model_dump()}
    fingerprint = run_fingerprint(contract, config, data.hashes, ENGINE_VERSION, settings)
    run_id = f"{config.experiment_id}_{fingerprint[:12]}"
    final = paths.results_dir / run_id
    if final.exists():
        raise RunError(f"this exact run already exists: {final}")

    primary = config.fill_mode or contract.fill.mode
    timings = [primary] + (["next_close"] if primary == "signal_close" else [])
    runs = {}
    for mode in timings:
        for cost_name, model in (("paper", paper), ("chosen", chosen)):
            runs[f"{mode}/{cost_name}"] = _simulate(contract, config, data, mode, model)

    first = data.trading.index[0].strftime("%Y-%m")
    last = data.trading.index[-1].strftime("%Y-%m")
    bars_per_year = 252.0 if data.frequency == "1d" else 12.0
    cases, trips = {}, {}
    for key, (result, _) in runs.items():
        trips[key] = round_trips(result)
        cases[key] = {
            **performance(result.equity, config.starting_capital, convention, data.lend_rate),
            **activity(result, trips[key], bars_per_year), "status": result.status,
        }

    main_key = f"{primary}/chosen"
    main = runs[main_key][0]
    comparison = compare(contract, config, convention, cases[f"{primary}/paper"], first, last)
    flags = []
    if data.survivorship_biased:
        flags.append("SURVIVORSHIP_BIASED: the data leaves out assets that disappeared")
    if config.data_fidelity == "proxy":
        flags.append("PROXY DATA: not the paper's series; this does not reproduce the paper")
    if primary == "signal_close":
        flags.append("OPTIMISTIC TIMING: filled at the very close that gave the signal; compare the next-close columns")
    if contract.variant != "base":
        added = any("quantforge_added" in sources for _, sources, _ in cited(contract))
        flags.append(f"VARIANT {contract.variant}: " + (
            "includes rules QuantForge added" if added else "differs from the paper by recorded decisions"))
    if main.status == "RUINED":
        flags.append("RUINED")

    later = "next close" if data.frequency == "1d" else "next bar (a month later)"
    when = {"signal_close": "signal close", "next_close": later, "next_open": "next open"}
    labels = {k: f"{when[k.split('/')[0]]}, {'paper costs' if k.endswith('paper') else 'your costs'}" for k in runs}
    cost_text = {
        "paper": f"{paper.model} {paper.params or ''} (rules {', '.join(s for s in contract.costs.sources)})",
        "chosen": f"{config.cost_profile}: {chosen.model} {chosen.params} (from: {chosen.source})",
    }
    report = write_report(
        contract=contract, config=config, convention=convention, cost_text=cost_text, cases=cases,
        labels=labels, comparison=comparison, flags=flags,
        checks=_checks(contract, data, check.warmup_bars, main, cases[main_key]),
        fingerprint=fingerprint, hashes=data.hashes, engine_version=ENGINE_VERSION, first=first, last=last)

    metrics = {"main": main_key, "cases": cases, "comparison": comparison,
               "yearly_returns": {k: yearly_returns(r.equity, config.starting_capital) for k, (r, _) in runs.items()}}

    staging_id = f".{run_id}.tmp"
    shutil.rmtree(paths.results_dir / staging_id, ignore_errors=True)
    folder = create_run_folder(paths.results_dir, staging_id, contract, config, fingerprint, settings)
    try:
        def stacked(frames: dict[str, pd.DataFrame]) -> pd.DataFrame:
            kept = [f.assign(case=k) for k, f in frames.items() if len(f)]
            return pd.concat(kept) if kept else next(iter(frames.values())).assign(case=pd.Series(dtype=str))

        stacked({k: pd.DataFrame({"equity": r.equity, "cash": r.cash, "costs": r.costs, "interest": r.interest})
                 for k, (r, _) in runs.items()}).to_parquet(folder / "equity.parquet")
        stacked({k: r.trades for k, (r, _) in runs.items()}).to_parquet(folder / "trades.parquet", index=False)
        stacked(trips).to_parquet(folder / "round_trips.parquet", index=False)
        main.weights.to_parquet(folder / "positions.parquet")
        stacked({k: r.events for k, (r, _) in runs.items()}).to_parquet(folder / "diagnostics.parquet", index=False)
        stacked({k: e for k, (_, e) in runs.items()}).to_parquet(folder / "exposure.parquet", index=False)
        (folder / "metrics.json").write_text(json.dumps(metrics, indent=2, sort_keys=True), encoding="utf-8")
        (folder / "report.md").write_text(report, encoding="utf-8")
        folder.rename(final)
    finally:
        shutil.rmtree(paths.results_dir / staging_id, ignore_errors=True)
    record_trial(repo_root, app_config, contract=contract.model_dump(mode="json"),
                 config=config.model_dump(mode="json"), costs=chosen.model_dump(), run_id=run_id,
                 fingerprint=fingerprint, metrics=metrics, periods_per_year=convention.periods_per_year)
    return RunOutcome(run_id, final, main.status, fingerprint, metrics)
