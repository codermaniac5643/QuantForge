# src/quantforge/backtesting/ranking_run.py
"""
Runs a ranking strategy: reads the daily tables, builds adjusted prices for
every share that was ever large enough, picks at each review and simulates.

`check` stops after the picking and shows no performance. `run` simulates, logs
the trial and keeps to the testing protocol (see research.py).

The rules file cites an approved spec but is not yet checked against it the way
a contract is; every report says so.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import pandas as pd
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from quantforge.backtesting import ranking
from quantforge.backtesting.costs import CostModel, load_cost_profile
from quantforge.backtesting.data import adjust, nse
from quantforge.backtesting.data.store import DatasetError
from quantforge.backtesting.experiment import BacktestPaths, _canonical
from quantforge.backtesting.metrics import Convention, performance, yearly_returns
from quantforge.backtesting.portfolio import PortfolioResult, simulate
from quantforge.backtesting.research import Benchmark, guard, record_trial

ENGINE_VERSION = "0.1.0"


class RankingExperiment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    experiment_id: str = Field(pattern=r"^[a-z0-9_]+$")
    contract_id: str
    start: date
    end: date
    starting_capital: float = Field(gt=0)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    cost_profile: str = Field(pattern=r"^[a-z0-9_]+$")   # asked on every run
    metric_convention: str
    whole_shares: bool
    dividends: bool                    # count cash dividends from NSE's notices
    fill: Literal["close", "next_open"]   # the owner's choice: the review day's close, or the next day's open
    benchmark: Benchmark


class NoReview(DatasetError):
    """No review date with enough history lies in the range."""


@dataclass
class Prepared:
    prices: pd.DataFrame
    picks: list[dict]                       # one per review
    targets: dict[str, dict]                # weighting method -> trade date -> weights
    adjustments: dict
    hashes: dict[str, str]
    dividends: pd.DataFrame | None = None


def _symbol_changes(data_dir: Path) -> tuple[bytes, bytes]:
    out = []
    for name in ("symbolchange.csv", "securities.csv"):
        path = nse.root(data_dir) / name
        if not path.is_file():
            raise DatasetError(f"{name} is missing: run `data nse adjust` first")
        out.append(path.read_bytes())
    return out[0], out[1]


def load_panel(data_dir: Path, series: list[str], changes: list) -> pd.DataFrame:
    """Every share's traded value by day, under today's symbol."""
    columns = ["date", "symbol", "series", "security", "value"]
    parts = []
    for path in sorted((nse.root(data_dir) / "daily").glob("*.parquet")):
        part = pd.read_parquet(path, columns=columns)
        parts.append(part[(part.symbol != "") & part.series.isin(series)])
    if not parts:
        raise DatasetError("no daily price tables: run `data nse build` first")
    panel = pd.concat(parts, ignore_index=True)
    panel["symbol"] = adjust.current_symbols(panel.symbol, panel.date, changes)
    panel["_rank"] = panel.series.map({s: i for i, s in enumerate(series)})
    return (panel.sort_values(["date", "symbol", "_rank"], kind="stable")
            .drop_duplicates(["date", "symbol"]).drop(columns=["_rank", "series"])
            .reset_index(drop=True))


def load_futures(data_dir: Path, changes: list) -> dict[pd.Timestamp, set[str]]:
    path = nse.root(data_dir) / "fno" / "members.parquet"
    if not path.is_file():
        raise DatasetError("no F&O lists: run `data nse fno` first")
    table = pd.read_parquet(path)
    table["symbol"] = adjust.current_symbols(table.symbol, table.date, changes)
    return {day: set(group.symbol) for day, group in table.groupby("date")}


def load_headline_members(data_dir: Path, changes: list) -> dict[pd.Timestamp, set[str]]:
    """The headline index's members on each date, under today's symbols."""
    path = nse.root(data_dir) / "index_members.parquet"
    if not path.is_file():
        raise DatasetError("no index members: run `data nse members` first")
    table = pd.read_parquet(path)
    table["symbol"] = adjust.current_symbols(table.symbol, table.date, changes)
    return {day: set(group.symbol) for day, group in table.groupby("date")}


def prepare(
    rules: ranking.RankingRules, config: RankingExperiment, data_dir: Path,
    adjust_settings: adjust.AdjustSettings, progress: Callable[[str], None] = lambda m: None,
    last_day_of: Callable[[pd.Period], pd.Timestamp | None] | None = None,
) -> Prepared:
    if config.contract_id != rules.contract_id:
        raise DatasetError(f"the experiment is for {config.contract_id!r}, not {rules.contract_id!r}")
    symbol_bytes, securities = _symbol_changes(data_dir)
    changes = adjust.parse_symbol_changes(symbol_bytes)
    progress("reading daily tables")
    panel = load_panel(data_dir, rules.universe.series, changes)
    days = pd.DatetimeIndex(panel.date.unique()).sort_values()
    found = ranking.reviews(days, rules, config.start, config.end, last_day_of)
    if not found:
        raise NoReview("no review date in the range has enough history")
    universes = [ranking.most_traded(panel, r, rules.universe) for r in found]
    union = set().union(*(u.index for u in universes))
    progress(f"{len(found)} reviews, {len(union)} shares ever in the universe; adjusting prices")
    settings = adjust_settings.model_copy(update={"series": rules.universe.series})
    target, report = adjust.build_adjusted(
        data_dir, settings, symbol_bytes, securities, chosen=union, name=rules.contract_id)
    prices = pd.read_parquet(
        target, columns=["date", "symbol", "open", "high", "low", "close", "factor", "break_after"])
    futures = load_futures(data_dir, changes) if rules.eligibility.require_futures else {}
    first_seen = panel.groupby("symbol").date.min()
    headline = (load_headline_members(data_dir, changes)
                if any(w.needs_turnover_floor for w in rules.weighting) else {})

    held: dict[str, set[str]] = {w.method: set() for w in rules.weighting}
    targets: dict[str, dict] = {w.method: {} for w in rules.weighting}
    picks = []
    for review, universe in zip(found, universes):
        listed = futures.get(review.trade_date) if rules.eligibility.require_futures else None
        table, left_out = ranking.scores(prices, review, universe, rules, first_seen, listed)
        reasons: dict[str, int] = {}
        for reason in left_out.values():
            reasons[reason] = reasons.get(reason, 0) + 1
        record = {"score_date": str(review.score_date.date()), "trade_date": str(review.trade_date.date()),
                  "universe": len(universe), "eligible": len(table), "left_out": reasons}
        # membership does not depend on the weights, so the first method stands for all
        main = rules.weighting[0].method
        chosen = ranking.select(table, held[main], rules.selection)
        if len(chosen) < rules.selection.count:
            record["short"] = len(chosen)
        record["new"] = len(set(chosen) - held[main])
        floor = None
        if headline:
            members = headline[review.score_date]
            traded = ranking.average_traded(panel, review, rules.universe.window_months)
            floor = float(traded.reindex(sorted(members)).dropna().min())
            record["turnover_floor"] = round(floor)
        for w in rules.weighting:
            targets[w.method][review.trade_date] = ranking.weights(
                table, chosen, w, floor if w.needs_turnover_floor else None)
            held[w.method] = set(chosen)
        record["picks"] = {s: round(float(v), 5) for s, v in targets[main][review.trade_date].items()}
        picks.append(record)
        progress(f"{record['trade_date']}: eligible {len(table)}, chosen {len(chosen)}, new {record['new']}")
    hashes = {"adjusted": hashlib.sha256(target.read_bytes()).hexdigest()}
    dividends = None
    if config.dividends:
        paid = target.with_name(f"{target.stem}_dividends.parquet")
        dividends = pd.read_parquet(paid)
        hashes["dividends"] = hashlib.sha256(paid.read_bytes()).hexdigest()
    fno_file = nse.root(data_dir) / "fno" / "members.parquet"
    if rules.eligibility.require_futures:
        hashes["futures"] = hashlib.sha256(fno_file.read_bytes()).hexdigest()
    return Prepared(prices, picks, targets, report, hashes, dividends)


def prepare_mix(
    rules: ranking.MixRules, config: RankingExperiment, data_dir: Path,
    adjust_settings: adjust.AdjustSettings, progress: Callable[[str], None] = lambda m: None,
    last_day_of: Callable[[pd.Period], pd.Timestamp | None] | None = None,
) -> Prepared:
    """Each component is prepared on its own; the shares are restored at every component review."""
    if config.contract_id != rules.contract_id:
        raise DatasetError(f"the experiment is for {config.contract_id!r}, not {rules.contract_id!r}")
    parts = []
    for component in rules.components:
        own = config.model_copy(update={"contract_id": component.rules.contract_id})
        progress(f"component {component.rules.contract_id}")
        parts.append(prepare(component.rules, own, data_dir, adjust_settings, progress, last_day_of))
    latest: list[pd.Series | None] = [None] * len(parts)
    method = [next(iter(p.targets)) for p in parts]
    dates = sorted({d for p, m in zip(parts, method) for d in p.targets[m]})
    combined, picks, held = {}, [], set()
    for day in dates:
        for i, (p, m) in enumerate(zip(parts, method)):
            if day in p.targets[m]:
                latest[i] = p.targets[m][day]
        if any(s is None for s in latest):
            continue                                    # a component has not started
        total = pd.concat([share * component.weight for component, share in zip(rules.components, latest)],
                          axis=1).fillna(0.0).sum(axis=1)
        combined[day] = total
        names = set(total.index)
        picks.append({"trade_date": str(day.date()), "new": len(names - held), "held": len(names),
                      "picks": {s: round(float(v), 5) for s, v in total.items()}})
        held = names
    if not combined:
        raise NoReview("no date on which every component has a target")
    prices = pd.concat([p.prices for p in parts], ignore_index=True).drop_duplicates(["date", "symbol"])
    adjustments = {k: [x for p in parts for x in p.adjustments.get(k, [])]
                   for k in parts[0].adjustments if isinstance(parts[0].adjustments[k], list)}
    hashes = {f"{c.rules.contract_id}_{k}": v for c, p in zip(rules.components, parts)
              for k, v in p.hashes.items()}
    paid = [p.dividends for p in parts if p.dividends is not None]
    dividends = (pd.concat(paid, ignore_index=True).drop_duplicates(["symbol", "ex_date", "amount"])
                 if paid else None)
    return Prepared(prices, picks, {"mix": combined}, adjustments, hashes, dividends)


def prepare_any(rules, config: RankingExperiment, data_dir: Path,
                adjust_settings: adjust.AdjustSettings, progress: Callable[[str], None] = lambda m: None,
                last_day_of: Callable[[pd.Period], pd.Timestamp | None] | None = None):
    if isinstance(rules, ranking.MixRules):
        return prepare_mix(rules, config, data_dir, adjust_settings, progress, last_day_of)
    return prepare(rules, config, data_dir, adjust_settings, progress, last_day_of)


def moves_while_held(result: PortfolioResult, adjustments: dict, end: pd.Timestamp) -> list[dict]:
    """Large moves with no known cause that touched money: each needs a person's look."""
    out = []
    holdings = result.trades.groupby("asset")
    for move in adjustments["unexplained_moves"]:
        if move["symbol"] not in holdings.groups or pd.Timestamp(move["date"]) > end:
            continue
        own = holdings.get_group(move["symbol"])
        if own.units[own.date <= pd.Timestamp(move["previous_date"])].sum() > 1e-9:
            out.append(move)
    return out


def run(
    rules: ranking.RankingRules | ranking.MixRules, config: RankingExperiment, *, repo_root: Path,
    paths: BacktestPaths, app_config: Path, progress: Callable[[str], None] = lambda m: None,
) -> tuple[str, Path, dict]:
    app = json.loads(app_config.read_text(encoding="utf-8"))
    chosen = load_cost_profile(app_config, config.cost_profile)
    convention = Convention.model_validate(app["metric_conventions"][config.metric_convention])
    rules_dump, config_dump = rules.model_dump(mode="json"), config.model_dump(mode="json")
    guard(repo_root, app_config, rules_dump, config_dump, chosen.model_dump())
    prepared = prepare_any(rules, config, paths.data_dir,
                           adjust.AdjustSettings(**app["nse_adjust"]), progress)
    settings = {"cost_profile": chosen.model_dump(), "metric_convention": convention.model_dump()}
    fingerprint = hashlib.sha256(_canonical(
        {"contract": rules_dump, "config": config_dump, "data": prepared.hashes,
         "engine": ENGINE_VERSION, "settings": settings}).encode("utf-8")).hexdigest()
    run_id = f"{config.experiment_id}_{fingerprint[:12]}"
    final = paths.results_dir / run_id
    if final.exists():
        raise DatasetError(f"this exact run already exists: {final}")

    results: dict[str, PortfolioResult] = {}
    for method, targets in prepared.targets.items():
        for name, model in (("chosen", chosen), ("no_costs", CostModel(model="none"))):
            progress(f"simulating {method}, {name}")
            results[f"{method}/{name}"] = simulate(
                prepared.prices, targets, config.starting_capital, model,
                pd.Timestamp(config.end), config.whole_shares, dividends=prepared.dividends,
                fill=config.fill)
    main = f"{next(iter(prepared.targets))}/chosen"
    cases = {}
    for key, result in results.items():
        years = len(result.equity) / convention.periods_per_year
        cases[key] = {
            **performance(result.equity, config.starting_capital, convention, None),
            "final_equity": float(result.equity.iloc[-1]),
            "costs_paid": float(result.costs.sum()),
            "turnover_per_year": float(result.trades.value.abs().sum() / result.equity.mean() / years),
            "average_cash_share": float((result.cash / result.equity).mean()),
            "orders": int(len(result.trades)),
            "dividends_received": 0.0 if result.income is None else float(result.income.cash.sum()),
        }
    odd = moves_while_held(results[main], prepared.adjustments, pd.Timestamp(config.end))
    metrics = {"main": main, "cases": cases,
               "yearly_returns": {k: yearly_returns(r.equity, config.starting_capital)
                                  for k, r in results.items()},
               "unexplained_moves_while_held": odd}

    lines = [f"# {rules.title}", "", f"Run {run_id}, {config.start} to {config.end}, "
             f"capital {config.currency} {config.starting_capital:,.0f}, costs {config.cost_profile}", "",
             "- FILLS: " + ("at the review day's close" if config.fill == "close"
                            else "at the next trading day's open"),
             "- DIVIDENDS: " + ("counted from NSE notices, before tax; cash earns nothing until invested"
                                if config.dividends else "NOT counted (price only)"),
             "- STAND-INS: our own rebuild, not the index; see the rules file's sources",
             "- NOT CONTRACT-CHECKED against the spec", "- Idle cash earns nothing", "",
             "| Case | Final capital | Yearly return | Worst drawdown | Sharpe | Costs paid | Dividends | Turnover a year |",
             "|---|---|---|---|---|---|---|---|"]
    for key, c in cases.items():
        sharpe = "-" if c["sharpe_ratio"] is None else f"{c['sharpe_ratio']:.2f}"
        lines.append(f"| {key} | {c['final_equity']:,.0f} | {c['annual_return']:.2%} | "
                     f"{c['max_drawdown']:.2%} | {sharpe} | {c['costs_paid']:,.0f} | "
                     f"{c['dividends_received']:,.0f} | {c['turnover_per_year']:.2f} |")
    lines += ["", "## Reviews", "", "| Trade date | Eligible | New names | Held |", "|---|---|---|---|"]
    lines += [f"| {p['trade_date']} | {p.get('eligible', '-')} | {p['new']} | {len(p['picks'])} |"
              for p in prepared.picks]
    lines += ["", f"## Large moves with no known cause while held: {len(odd)}", ""]
    lines += [f"- {m['date']} {m['symbol']}: {m['move']:+.1%}" for m in odd]
    report = "\n".join(lines) + "\n"

    staging = paths.results_dir / f".{run_id}.tmp"
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True)
    try:
        def save(name: str, value: object) -> None:
            (staging / name).write_text(json.dumps(value, indent=2), encoding="utf-8")

        def stacked(frames: list[pd.DataFrame], name: str) -> None:
            kept = [f for f in frames if len(f)] or frames[:1]
            pd.concat(kept).to_parquet(staging / name)

        save("contract.json", rules_dump)
        save("config.json", {"fingerprint": fingerprint, "config": config_dump,
                             "settings": settings, "data": prepared.hashes})
        save("metrics.json", metrics)
        save("picks.json", prepared.picks)
        stacked([pd.DataFrame({"equity": r.equity, "cash": r.cash, "costs": r.costs}).assign(case=k)
                 for k, r in results.items()], "equity.parquet")
        stacked([r.trades.assign(case=k) for k, r in results.items()], "trades.parquet")
        stacked([r.events.assign(case=k) for k, r in results.items()], "events.parquet")
        (staging / "report.md").write_text(report, encoding="utf-8")
        staging.rename(final)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    record_trial(repo_root, app_config, contract=rules_dump, config=config_dump,
                 costs=chosen.model_dump(), run_id=run_id, fingerprint=fingerprint,
                 metrics=metrics, periods_per_year=convention.periods_per_year)
    return run_id, final, metrics
