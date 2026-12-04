# src/quantforge/backtesting/intraday_runner.py
"""
One intraday run: check, load, simulate every case, measure, write.

Every run is simulated with no costs and with the chosen profile, filled at the
decision price and one minute later, at the contract's leverage cap and at any
comparison caps the experiment names.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from datetime import date
from pathlib import Path
from typing import Literal

import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, model_validator

from quantforge.backtesting.checker import ContractState, check_contract, cited
from quantforge.backtesting.contract import StrategyContract, param_value
from quantforge.backtesting.costs import CostModel, load_cost_profile
from quantforge.backtesting.experiment import BacktestPaths, _canonical
from quantforge.backtesting.intraday import (
    DataRules, IntradayResult, build_grid, make_signals, simulate_intraday, split_sessions,
)
from quantforge.backtesting.metrics import Convention, performance, yearly_returns
from quantforge.backtesting.report import FEW_TRADES, shown
from quantforge.backtesting.research import guard, record_trial
from quantforge.backtesting.runner import RunError, RunOutcome, _convention

INTRADAY_ENGINE_VERSION = "0.1.0"
_FIGURES = ("annual_return", "volatility", "sharpe_ratio", "max_drawdown")


class IntradayExperiment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    experiment_id: str = Field(pattern=r"^[a-z0-9_]+$")
    contract_id: str
    minute_dataset: str = Field(pattern=r"^[a-z0-9_]+$")
    start: date
    end: date
    starting_capital: float = Field(gt=0)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    data_fidelity: Literal["paper_source", "proxy"]
    metric_convention: str
    cost_profile: str = Field(pattern=r"^[a-z0-9_]+$")   # --costs on every run
    also_leverage_caps: list[float] = Field(default_factory=list)
    # the user's choices about the data; see DataRules
    day_open: Literal["first_bar_open", "first_bar_close"]
    vwap_first_bar: Literal["typical_price", "close"]
    min_session_bars: int = Field(ge=1)
    missing_decision_bar: Literal["last_price", "no_decision"]

    @model_validator(mode="after")
    def dates_in_order(self) -> "IntradayExperiment":
        if self.start >= self.end:
            raise ValueError("start must be before end")
        if any(c <= 0 for c in self.also_leverage_caps):
            raise ValueError("leverage caps must be positive")
        return self

    def rules(self) -> DataRules:
        return DataRules(self.day_open, self.vwap_first_bar, self.min_session_bars,
                         self.missing_decision_bar)


def load_minutes(data_dir: Path, dataset_id: str) -> tuple[pd.DataFrame, str]:
    folder = data_dir / "minute" / dataset_id
    if not (folder / "manifest.json").is_file():
        raise RunError(f"minute data set {dataset_id} is not in {data_dir / 'minute'}")
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    raw = (folder / "data.parquet").read_bytes()
    if hashlib.sha256(raw).hexdigest() != manifest["data_sha256"]:
        raise RunError(f"{dataset_id}: file differs from its manifest")
    return pd.read_parquet(folder / "data.parquet"), manifest["data_sha256"]


def _figures(result: IntradayResult, capital: float, convention: Convention) -> dict:
    trips = result.trips
    days = len(result.equity)
    wins = trips[trips.profit > 0]
    losses = trips[trips.profit <= 0]

    def mean(series: pd.Series) -> float | None:
        return None if series.empty else float(series.mean())

    return {
        **performance(result.equity, capital, convention, None),
        "status": result.status,
        "final_equity": float(result.equity.iloc[-1]),
        "total_return": float(result.equity.iloc[-1] / capital - 1),
        "positions_closed": int(len(trips)),
        "trades_per_day": len(trips) / days,
        "win_rate": float(len(wins) / len(trips)) if len(trips) else None,
        "average_winning_move": mean(wins.price_move),
        "average_losing_move": mean(losses.price_move),
        "long_positions": int((trips.side == "long").sum()),
        "long_profit": float(trips.profit[trips.side == "long"].sum()),
        "short_profit": float(trips.profit[trips.side == "short"].sum()),
        "costs_paid": float(trips.cost.sum()),
        "exits_by_reason": {k: int(v) for k, v in trips.exit_reason.value_counts().sort_index().items()},
        "days_with_a_trade": int(trips.entry_time.dt.normalize().nunique()) if len(trips) else 0,
    }


def _report(contract, config, convention, cases, labels, benchmark, flags, checks, cost_text,
            fingerprint, data_hash, yearly) -> str:
    def pct(v):
        return "-" if v is None else f"{v:.2%}"

    lines = [f"# Backtest report: {contract.title}", "",
             f"{config.experiment_id}: {config.start} to {config.end}, "
             f"{config.starting_capital:,.0f} {config.currency}", ""]
    lines += [f"**{f}**" for f in flags] + [""]
    for cap_label, keys in labels.items():
        lines += [f"## Results, leverage up to {cap_label}", "",
                  "| | " + " | ".join(keys.values()) + " |", "|" + "---|" * (len(keys) + 1)]
        rows = [("Yearly return", lambda c: shown(c["annual_return"], "annual_return")),
                ("Volatility", lambda c: shown(c["volatility"], "volatility")),
                ("Sharpe ratio", lambda c: shown(c["sharpe_ratio"], "sharpe_ratio")),
                ("Worst drawdown (daily closes)", lambda c: shown(c["max_drawdown"], "max_drawdown")),
                ("Total return", lambda c: pct(c["total_return"])),
                ("Positions", lambda c: f"{c['positions_closed']:,}"),
                ("Positions per day", lambda c: f"{c['trades_per_day']:.2f}"),
                ("Winners", lambda c: pct(c["win_rate"])),
                ("Average winner (price move)", lambda c: pct(c["average_winning_move"])),
                ("Average loser (price move)", lambda c: pct(c["average_losing_move"])),
                ("Profit from longs", lambda c: f"{c['long_profit']:,.0f}"),
                ("Profit from shorts", lambda c: f"{c['short_profit']:,.0f}"),
                ("Costs paid", lambda c: f"{c['costs_paid']:,.0f}"),
                ("Final equity", lambda c: f"{c['final_equity']:,.0f}")]
        lines += [f"| {name} | " + " | ".join(get(cases[k]) for k in keys) + " |" for name, get in rows]
        lines.append("")
    lines += ["## Buy and hold the instrument, no costs, no dividends", "",
              " | ".join(f"{m.replace('_', ' ')} {shown(benchmark[m], m)}" for m in _FIGURES), "",
              "## Yearly returns (main case)", "", "| Year | Strategy | Buy and hold |", "|---|---|---|"]
    lines += [f"| {y} | {pct(v)} | {pct(yearly['hold'].get(y))} |" for y, v in yearly["strategy"].items()]
    main = cases[next(iter(next(iter(labels.values()))))]
    lines += ["", "## Why positions closed (first case)", ""]
    lines += [f"- {k}: {v:,}" for k, v in main["exits_by_reason"].items()]
    lines += ["", "## Costs", ""] + [f"- {t}" for t in cost_text]
    lines += ["", "## Choices and decisions behind this run", "",
              f"- Day's open: {config.day_open}; first bar in VWAP: {config.vwap_first_bar}",
              f"- Sessions under {config.min_session_bars} bars are skipped; "
              f"missing decision minute: {config.missing_decision_bar}",
              f"- Data: {config.data_fidelity}"]
    lines += [f"- {d.text} (decided by {d.decided_by or 'nobody yet'})" for d in contract.decisions]
    lines += ["", "## Checks and warnings", ""] + [f"- {c}" for c in checks]
    lines += ["", "## How figures are computed", "",
              f"{config.metric_convention}: daily returns, {convention.periods_per_year} a year, "
              f"Sharpe = mean over volatility. {convention.source}", "",
              "## Reproducing this run", "", f"- Fingerprint: {fingerprint}",
              f"- Engine: intraday {INTRADAY_ENGINE_VERSION}",
              f"- Contract: {contract.contract_id} version {contract.contract_version}",
              f"- Data {config.minute_dataset}: {data_hash}", ""]
    return "\n".join(lines)


def run_intraday(
    contract: StrategyContract, config: IntradayExperiment, *, spec: dict, spec_status: str,
    repo_root: Path, paths: BacktestPaths, app_config: Path,
) -> RunOutcome:
    if config.contract_id != contract.contract_id:
        raise RunError(f"the experiment is for contract {config.contract_id!r}, not {contract.contract_id!r}")
    check = check_contract(contract, spec, spec_status, repo_root)
    if check.state is not ContractState.READY:
        problems = check.errors + check.clarifications + check.missing_capabilities
        raise RunError(f"contract is {check.state.value}: {'; '.join(problems)}")
    if contract.bar != "1min" or len(contract.universe.assets or []) != 1:
        raise RunError("the intraday engine runs 1min contracts on one instrument")
    if contract.costs.model != "none":
        raise RunError("the contract's own cost model is not applied intraday; record costs as a decision")
    convention = _convention(app_config, config.metric_convention)
    chosen = load_cost_profile(app_config, config.cost_profile)
    guard(repo_root, app_config, contract.model_dump(mode="json"), config.model_dump(mode="json"),
          chosen.model_dump())
    frame, data_hash = load_minutes(paths.data_dir, config.minute_dataset)
    frame = frame[frame.time < pd.Timestamp(config.end) + pd.Timedelta(days=1)].reset_index(drop=True)
    sessions = split_sessions(frame, contract.session.open, contract.session.close, config.rules())
    grid = build_grid(contract, sessions, config.rules())
    start = next((i for i, d in enumerate(sessions.days) if d >= pd.Timestamp(config.start)), None)
    if start is None or start < 1:
        raise RunError("the data needs sessions before the start date and on or after it")

    contract_cap = param_value(contract.sizing.params["cap"])
    caps = [contract_cap] + [c for c in config.also_leverage_caps if c != contract_cap]
    fills = ("signal_close", "next_close")
    costs = {"none": CostModel(model="none"), "chosen": chosen}
    when = {"signal_close": "at decision", "next_close": "one minute later"}
    what = {"none": "no costs", "chosen": "your costs"}
    results, cases, labels = {}, {}, {}
    for cap in caps:
        signals = make_signals(contract, grid, len(sessions.days), cap)
        if start >= len(sessions.days) or not np.isfinite(signals.leverage[start]):
            raise RunError(f"not enough history before {config.start} to size the first day")
        names = labels[f"{cap:g}x"] = {}
        for mode in fills:
            for cost in ("chosen", "none"):
                key = f"{mode}/{cost}/{cap:g}x"
                results[key] = simulate_intraday(sessions, signals, start=start,
                                                 capital=config.starting_capital,
                                                 costs=costs[cost], fill_mode=mode)
                cases[key] = _figures(results[key], config.starting_capital, convention)
                names[key] = f"{when[mode]}, {what[cost]}"
    main_key = f"signal_close/chosen/{contract_cap:g}x"
    main = results[main_key]

    closes = pd.Series([b.close.iloc[-1] for b in sessions.bars], index=pd.DatetimeIndex(sessions.days))
    hold = config.starting_capital * closes.iloc[start:] / closes.iloc[start - 1]
    benchmark = performance(hold, config.starting_capital, convention, None)

    flags = []
    if config.data_fidelity == "proxy":
        flags.append("PROXY DATA: not the paper's instrument or market; this does not reproduce the paper")
    flags.append("OPTIMISTIC TIMING in the 'at decision' columns: filled at the price that gave the signal")
    if contract.variant != "base":
        added = any("quantforge_added" in sources for _, sources, _ in cited(contract))
        flags.append(f"VARIANT {contract.variant}: " + (
            "includes rules QuantForge added" if added else "differs from the paper by recorded decisions"))
    traded = sessions.days[start:]
    skipped = [d for d in sessions.skipped if d >= traded[0].date().isoformat()]
    checks = [
        f"Days traded: {len(traded)} ({traded[0].date()} to {traded[-1].date()}); "
        f"warmup days before: {start}",
        f"Special short sessions skipped in the period: {len(skipped)} ({', '.join(skipped) or 'none'})",
        f"Decision minutes with no bar, all data: {grid.missing_decision_bars}",
        "No financing cost or interest is charged, as in the paper; positions are closed every day",
        "Short selling is assumed always possible; borrowing limits and broker rules are not modelled",
    ]
    if cases[main_key]["positions_closed"] < FEW_TRADES:
        checks.append(f"Fewer than {FEW_TRADES} positions say little")
    cost_text = [
        "The paper charges $0.0035 commission and $0.001 slippage per share (spec rules bt_7, bt_8); "
        "these do not apply to this instrument and are not used",
        f"Your choice for this run: {config.cost_profile}: {chosen.model} {chosen.params} "
        f"(from: {chosen.source})",
    ]
    settings = {"cost_profile": chosen.model_dump(), "metric_convention": convention.model_dump()}
    fingerprint = hashlib.sha256(_canonical({
        "contract": contract.model_dump(mode="json"), "config": config.model_dump(mode="json"),
        "data": data_hash, "engine": INTRADAY_ENGINE_VERSION, "settings": settings,
    }).encode("utf-8")).hexdigest()
    run_id = f"{config.experiment_id}_{fingerprint[:12]}"
    final = paths.results_dir / run_id
    if final.exists():
        raise RunError(f"this exact run already exists: {final}")
    yearly = {"strategy": yearly_returns(main.equity, config.starting_capital),
              "hold": yearly_returns(hold, config.starting_capital)}
    report = _report(contract, config, convention, cases, labels, benchmark, flags, checks, cost_text,
                     fingerprint, data_hash, yearly)
    metrics = {"main": main_key, "cases": cases, "benchmark": benchmark, "comparison": [],
               "yearly_returns": yearly}

    staging = paths.results_dir / f".{run_id}.tmp"
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)
    try:
        def stacked(pick) -> pd.DataFrame:
            kept = [pick(r).assign(case=k) for k, r in results.items() if len(pick(r))]
            return pd.concat(kept) if kept else pick(main).assign(case=pd.Series(dtype=str))

        stacked(lambda r: r.equity.to_frame("equity").reset_index()).to_parquet(staging / "equity.parquet", index=False)
        stacked(lambda r: r.trades).to_parquet(staging / "trades.parquet", index=False)
        stacked(lambda r: r.trips).to_parquet(staging / "round_trips.parquet", index=False)
        (staging / "contract.json").write_text(
            json.dumps(contract.model_dump(mode="json"), indent=2), encoding="utf-8")
        (staging / "config.json").write_text(json.dumps(
            {"fingerprint": fingerprint, "config": config.model_dump(mode="json"), "settings": settings},
            indent=2), encoding="utf-8")
        (staging / "metrics.json").write_text(json.dumps(metrics, indent=2, sort_keys=True), encoding="utf-8")
        (staging / "report.md").write_text(report, encoding="utf-8")
        staging.rename(final)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    record_trial(repo_root, app_config, contract=contract.model_dump(mode="json"),
                 config=config.model_dump(mode="json"), costs=chosen.model_dump(), run_id=run_id,
                 fingerprint=fingerprint, metrics=metrics, periods_per_year=convention.periods_per_year)
    return RunOutcome(run_id, final, main.status, fingerprint, metrics)
