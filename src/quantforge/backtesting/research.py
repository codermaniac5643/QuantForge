# src/quantforge/backtesting/research.py
"""
The testing protocol: period split, a locked final period, a log of every run,
and the figures that say how far a result can be trusted.

    research_log/trials.jsonl    one line per run, never rewritten
    research_log/freezes.jsonl   strategies frozen before their final test

A final-period run needs a freeze of exactly the same rules, settings and costs,
and that freeze can be used once. Nothing here calls an LLM.
"""

from __future__ import annotations

import hashlib
import json
import math
from datetime import date, datetime, timezone
from pathlib import Path
from statistics import NormalDist

import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, model_validator

from quantforge.backtesting.data.store import load_dataset
from quantforge.backtesting.experiment import _canonical
from quantforge.backtesting.metrics import Convention, performance, yearly_returns

_NORMAL = NormalDist()
_EULER = 0.5772156649015329
_PERCENT = ("annual_return", "volatility", "max_drawdown")


class ResearchError(ValueError):
    """The protocol does not allow this."""


class Benchmark(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dataset: str
    series: str
    note: str


class Bootstrap(BaseModel):
    model_config = ConfigDict(extra="forbid")

    samples: int = Field(ge=100)
    block_days: int = Field(ge=1)
    seed: int


class Protocol(BaseModel):
    model_config = ConfigDict(extra="forbid")

    currencies: list[str] = Field(min_length=1)
    design: tuple[date, date]
    validation: tuple[date, date]
    final: tuple[date, date]
    benchmark: Benchmark
    max_drawdown_limit: float = Field(gt=0, le=100)     # percent
    bootstrap: Bootstrap

    @model_validator(mode="after")
    def periods_follow_each_other(self) -> "Protocol":
        spans = (self.design, self.validation, self.final)
        ordered = [d for span in spans for d in span]
        if ordered != sorted(ordered) or self.design[1] >= self.validation[0] \
                or self.validation[1] >= self.final[0]:
            raise ValueError("design, validation and final must follow each other without overlap")
        return self

    def touched(self, start: date, end: date) -> list[str]:
        spans = (("design", self.design), ("validation", self.validation), ("final", self.final))
        found = [name for name, (first, last) in spans if start <= last and end >= first]
        if end > self.final[1] and "final" not in found:
            found.append("final")           # anything later is just as unseen
        return found


class Research(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ledger: str
    freezes: str
    protocols: dict[str, Protocol] = Field(default_factory=dict)

    def protocol_for(self, currency: str) -> tuple[str, Protocol] | None:
        found = [(n, p) for n, p in self.protocols.items() if currency in p.currencies]
        if len(found) > 1:
            raise ResearchError(f"more than one protocol covers {currency}")
        return found[0] if found else None


def load_research(app_config: Path) -> Research | None:
    block = json.loads(app_config.read_text(encoding="utf-8")).get("research")
    return None if block is None else Research.model_validate(block)


def read_lines(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    out = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if line.strip():
            try:
                out.append(json.loads(line))
            except ValueError as error:
                raise ResearchError(f"{path} line {number} is damaged; the log is not rewritten") from error
    return out


def _append(path: Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, sort_keys=True) + "\n")


def freeze_key(contract: dict, config: dict, costs: dict) -> str:
    """The rules, settings and costs, whatever the dates and the experiment's name."""
    settings = {k: v for k, v in config.items()
                if k not in ("experiment_id", "start", "end", "cost_profile")}
    return hashlib.sha256(_canonical(
        {"contract": contract, "settings": settings, "costs": costs}).encode("utf-8")).hexdigest()


def guard(repo_root: Path, app_config: Path, contract: dict, config: dict, costs: dict) -> None:
    """Refuse a run on the final period that is not frozen, or that was already made."""
    research = load_research(app_config)
    found = research and research.protocol_for(config["currency"])
    if not found:
        return
    name, protocol = found
    if "final" not in protocol.touched(date.fromisoformat(config["start"]),
                                       date.fromisoformat(config["end"])):
        return
    key = freeze_key(contract, config, costs)
    if not any(f["freeze_key"] == key for f in read_lines(repo_root / research.freezes)):
        raise ResearchError(
            f"this run reaches the final test period of {name} (from {protocol.final[0]}). "
            f"End it by {protocol.validation[1]}, or freeze these exact rules, settings and costs "
            "first: quantforge backtest research freeze")
    used = [t for t in read_lines(repo_root / research.ledger)
            if t["freeze_key"] == key and "final" in t["periods"]]
    if used:
        raise ResearchError(f"the final test of this frozen strategy was already run: {used[0]['run_id']}")


def freeze(
    repo_root: Path, app_config: Path, contract: dict, config: dict, costs: dict, by: str,
    now: datetime | None = None,
) -> dict:
    research = load_research(app_config)
    if not research or not research.protocol_for(config["currency"]):
        raise ResearchError(f"no testing protocol covers {config['currency']}")
    if not by.strip():
        raise ResearchError("say who is freezing the strategy")
    key = freeze_key(contract, config, costs)
    if any(f["freeze_key"] == key for f in read_lines(repo_root / research.freezes)):
        raise ResearchError("these exact rules, settings and costs are already frozen")
    seen = [t["run_id"] for t in read_lines(repo_root / research.ledger)
            if t["freeze_key"] == key and "final" in t["periods"]]
    if seen:
        raise ResearchError(f"the final period was already seen for this strategy: {seen[0]}")
    record = {"freeze_key": key, "contract_id": contract["contract_id"], "strategy_id": contract["strategy_id"],
              "frozen_by": by.strip(), "frozen_at": (now or datetime.now(timezone.utc)).isoformat()}
    _append(repo_root / research.freezes, record)
    return record


def record_trial(
    repo_root: Path, app_config: Path, *, contract: dict, config: dict, costs: dict,
    run_id: str, fingerprint: str, metrics: dict, periods_per_year: int,
    now: datetime | None = None,
) -> None:
    """Every finished run is a trial. The same fingerprint is logged once."""
    research = load_research(app_config)
    if not research:
        return
    ledger = repo_root / research.ledger
    if any(t["fingerprint"] == fingerprint for t in read_lines(ledger)):
        return
    found = research.protocol_for(config["currency"])
    periods = (found[1].touched(date.fromisoformat(config["start"]), date.fromisoformat(config["end"]))
               if found else [])
    main = metrics["cases"][metrics["main"]]
    sharpe = main.get("sharpe_ratio")
    _append(ledger, {
        "recorded_at": (now or datetime.now(timezone.utc)).isoformat(), "run_id": run_id,
        "fingerprint": fingerprint, "freeze_key": freeze_key(contract, config, costs),
        "strategy_id": contract["strategy_id"], "contract_id": contract["contract_id"],
        "variant": contract["variant"], "protocol": found[0] if found else None, "periods": periods,
        "start": config["start"], "end": config["end"], "currency": config["currency"],
        "cost_profile": config["cost_profile"], "annual_return": main.get("annual_return"),
        "max_drawdown": main.get("max_drawdown"), "sharpe_ratio": sharpe,
        "periods_per_year": periods_per_year,
        "sharpe_per_period": None if sharpe is None else sharpe / math.sqrt(periods_per_year),
    })


def backfill(repo_root: Path, app_config: Path, results_dir: Path) -> int:
    """Log runs made before the log existed."""
    research = load_research(app_config)
    if not research:
        raise ResearchError("no research block in the configuration")
    before = len(read_lines(repo_root / research.ledger))
    for folder in sorted(p for p in results_dir.glob("*") if (p / "metrics.json").is_file()):
        stored = json.loads((folder / "config.json").read_text(encoding="utf-8"))
        record_trial(
            repo_root, app_config,
            contract=json.loads((folder / "contract.json").read_text(encoding="utf-8")),
            config=stored["config"], costs=stored["settings"]["cost_profile"], run_id=folder.name,
            fingerprint=stored["fingerprint"],
            metrics=json.loads((folder / "metrics.json").read_text(encoding="utf-8")),
            periods_per_year=stored["settings"]["metric_convention"]["periods_per_year"],
            now=datetime.fromtimestamp((folder / "metrics.json").stat().st_mtime, timezone.utc))
    return len(read_lines(repo_root / research.ledger)) - before


# ---------------------------------------------------------------------------
# How far to trust a result
# ---------------------------------------------------------------------------


def deflated_sharpe(returns: np.ndarray, trial_sharpes: list[float]) -> dict:
    """
    Bailey and Lopez de Prado (2014). The chance that the true per-period Sharpe
    ratio is above what the best of this many trials would show by luck.
    """
    returns = np.asarray(returns, float)
    n = len(returns)
    spread = returns.std(ddof=1) if n > 2 else 0.0
    if not spread > 0:
        return {"probability": None, "luck_threshold": None, "trials": len(trial_sharpes)}
    sharpe = returns.mean() / spread
    centred = (returns - returns.mean()) / returns.std(ddof=0)
    skew, kurtosis = float((centred ** 3).mean()), float((centred ** 4).mean())
    trials = len(trial_sharpes)
    threshold = 0.0
    if trials >= 2:
        deviation = float(np.std(trial_sharpes, ddof=1))
        threshold = deviation * ((1 - _EULER) * _NORMAL.inv_cdf(1 - 1 / trials)
                                 + _EULER * _NORMAL.inv_cdf(1 - 1 / (trials * math.e)))
    variance = 1 - skew * sharpe + (kurtosis - 1) / 4 * sharpe ** 2
    probability = (_NORMAL.cdf((sharpe - threshold) * math.sqrt(n - 1) / math.sqrt(variance))
                   if variance > 0 else None)
    return {"probability": probability, "luck_threshold": threshold, "trials": trials}


def bootstrap(returns: np.ndarray, settings: Bootstrap, periods_per_year: int) -> dict[str, list[float]]:
    """5th, 50th and 95th percentile of yearly return and worst drawdown over re-sampled blocks."""
    returns = np.asarray(returns, float)
    n = len(returns)
    block = min(settings.block_days, n)
    rng = np.random.default_rng(settings.seed)
    starts = rng.integers(0, n, (settings.samples, math.ceil(n / block)))
    picks = (starts[:, :, None] + np.arange(block)).reshape(settings.samples, -1)[:, :n] % n
    paths = np.cumprod(1 + returns[picks], axis=1)
    annual = np.where(paths[:, -1] > 0, np.abs(paths[:, -1]) ** (periods_per_year / n) - 1, -1.0)
    peaks = np.maximum(np.maximum.accumulate(paths, axis=1), 1.0)
    drawdown = (1 - paths / peaks).max(axis=1)
    return {"annual_return": [float(v) for v in np.percentile(annual, [5, 50, 95])],
            "max_drawdown": [float(v) for v in np.percentile(drawdown, [5, 50, 95])]}


def _equity(folder: Path, case: str) -> pd.Series:
    table = pd.read_parquet(folder / "equity.parquet")
    table = table[table.case == case]
    if "date" in table.columns:
        table = table.set_index("date")
    return table.equity.astype(float).rename_axis("date")


def _shown(value: float | None, metric: str) -> str:
    if value is None:
        return "-"
    return f"{value:.2%}" if metric in _PERCENT else f"{value:.2f}"


def rolling_windows(equity: pd.Series, held: pd.Series, years: int, per_year: int = 252) -> dict | None:
    """How often a holding of `years` years beat the benchmark. Windows overlap, so they are not independent."""
    steps = years * per_year
    if len(equity) <= steps:
        return None
    ours = equity / equity.shift(steps) - 1
    theirs = held / held.shift(steps) - 1
    gap = (ours - theirs).dropna()
    pace = ((1 + ours.dropna()) ** (1 / years) - 1)
    return {"windows": int(len(gap)), "beat": float((gap > 0).mean()), "median_gap": float(gap.median()),
            "worst_gap": float(gap.min()), "worst_pace": float(pace.min()), "median_pace": float(pace.median())}


def _ratio(figures: dict) -> float | None:
    return figures["annual_return"] / figures["max_drawdown"] if figures["max_drawdown"] else None


def _scored(app_config: Path, folder: Path, data_dir: Path) -> dict:
    """A run's main case and the benchmark held over the same days, with the four pass marks."""
    research = load_research(app_config)
    stored = json.loads((folder / "config.json").read_text(encoding="utf-8"))
    config = stored["config"]
    found = research and research.protocol_for(config["currency"])
    if not found:
        raise ResearchError(f"no testing protocol covers {config['currency']}")
    name, protocol = found
    metrics = json.loads((folder / "metrics.json").read_text(encoding="utf-8"))
    contract = json.loads((folder / "contract.json").read_text(encoding="utf-8"))
    convention = Convention.model_validate(stored["settings"]["metric_convention"])
    capital = float(config["starting_capital"])
    equity = _equity(folder, metrics["main"])
    # a run may name its own benchmark; it is then part of what gets frozen
    benchmark = Benchmark.model_validate(config["benchmark"]) if config.get("benchmark") else protocol.benchmark
    data = load_dataset(data_dir, benchmark.dataset)
    level = data.frame[benchmark.series].dropna()
    aligned = level.reindex(equity.index.union(level.index)).sort_index().ffill().reindex(equity.index)
    if aligned.isna().any():
        raise ResearchError("the benchmark does not cover the run's dates")
    held = capital * aligned / aligned.iloc[0]
    ours = performance(equity, capital, convention, None)
    theirs = performance(held, capital, convention, None)
    limit = protocol.max_drawdown_limit / 100
    marks = [(f"Worst drawdown within {protocol.max_drawdown_limit:g}%", ours["max_drawdown"] <= limit),
             ("Yearly return above the benchmark", ours["annual_return"] > theirs["annual_return"])]
    for label, a, b in (("Sharpe ratio", ours["sharpe_ratio"], theirs["sharpe_ratio"]),
                        ("Return / drawdown", _ratio(ours), _ratio(theirs))):
        marks.append((f"{label} above the benchmark", None if a is None or b is None else a > b))
    return {"research": research, "name": name, "protocol": protocol, "config": config, "metrics": metrics,
            "contract": contract, "convention": convention, "capital": capital, "equity": equity,
            "benchmark": benchmark, "held": held, "ours": ours, "theirs": theirs, "marks": marks}


def score(app_config: Path, folder: Path, data_dir: Path, curve_points: int = 0) -> dict:
    """The four pass marks of a run's main case, as plain numbers (for the app's strategy page).
    With curve_points, also the main case and the benchmark held from the same capital, sampled."""
    s = _scored(app_config, folder, data_dir)
    curve = None
    if curve_points:
        step = max(1, len(s["equity"]) // curve_points)
        rows = list(range(0, len(s["equity"]), step))
        rows += [len(s["equity"]) - 1] if rows[-1] != len(s["equity"]) - 1 else []
        curve = {"dates": [str(pd.Timestamp(d).date()) for d in s["equity"].index[rows]],
                 "strategy": [round(float(v), 2) for v in s["equity"].iloc[rows]],
                 "benchmark": [round(float(v), 2) for v in s["held"].iloc[rows]]}
    keys = ("annual_return", "volatility", "sharpe_ratio", "max_drawdown")
    side = lambda f: {**{k: f[k] for k in keys}, "return_over_drawdown": _ratio(f)}  # noqa: E731
    return {"case": s["metrics"]["main"], "protocol": s["name"], "benchmark": s["benchmark"].series,
            "benchmark_note": s["benchmark"].note, "strategy": side(s["ours"]), "held_benchmark": side(s["theirs"]),
            "marks": [{"mark": label, "passed": passed} for label, passed in s["marks"]],
            "passed": sum(1 for _, passed in s["marks"] if passed), "out_of": len(s["marks"]),
            "periods": s["protocol"].touched(date.fromisoformat(s["config"]["start"]),
                                             date.fromisoformat(s["config"]["end"])),
            "starting_capital": s["capital"], "final_capital": float(s["equity"].iloc[-1]),
            "benchmark_final_capital": float(s["held"].iloc[-1]), "curve": curve}


def evaluate(repo_root: Path, app_config: Path, folder: Path, data_dir: Path) -> str:
    """Write evaluation.md beside a run's report and return it."""
    s = _scored(app_config, folder, data_dir)
    research, name, protocol, config = s["research"], s["name"], s["protocol"], s["config"]
    metrics, contract, convention, capital = s["metrics"], s["contract"], s["convention"], s["capital"]
    equity, benchmark, held, ours, theirs = s["equity"], s["benchmark"], s["held"], s["ours"], s["theirs"]
    ratio = _ratio

    rows = [("Yearly return", "annual_return"), ("Volatility", "volatility"),
            ("Sharpe ratio", "sharpe_ratio"), ("Worst drawdown", "max_drawdown")]
    lines = [f"# Evaluation: {contract['title']}", "",
             f"Run {folder.name}, protocol {name}, {config['start']} to {config['end']}, "
             f"costs {config['cost_profile']}, case {metrics['main']}", "",
             f"Periods used: {', '.join(protocol.touched(date.fromisoformat(config['start']), date.fromisoformat(config['end']))) or 'none'}",
             "", "## Against the benchmark", "", f"| | Strategy | {benchmark.series} |", "|---|---|---|"]
    lines += [f"| {label} | {_shown(ours[key], key)} | {_shown(theirs[key], key)} |" for label, key in rows]
    lines += [f"| Return / drawdown | {_shown(ratio(ours), 'ratio')} | {_shown(ratio(theirs), 'ratio')} |",
              "", f"Benchmark: {benchmark.note}", "", "## Pass marks", ""]

    lines += [f"- {label}: " + ("not computed" if passed is None else "PASS" if passed else "FAIL")
              for label, passed in s["marks"]]

    lines += ["", "## By period", "", "| Period | Strategy return | Drawdown | Benchmark return | Drawdown |",
              "|---|---|---|---|---|"]
    for label, (first, last) in (("design", protocol.design), ("validation", protocol.validation),
                                 ("final", protocol.final)):
        inside = (equity.index >= pd.Timestamp(first)) & (equity.index <= pd.Timestamp(last))
        if inside.sum() < 3:
            continue
        cells = []
        for series in (equity, held):
            earlier = series[series.index < pd.Timestamp(first)]
            start_value = float(earlier.iloc[-1]) if len(earlier) else capital
            figures = performance(series[inside], start_value, convention, None)
            cells += [_shown(figures["annual_return"], "annual_return"),
                      _shown(figures["max_drawdown"], "max_drawdown")]
        lines.append(f"| {label} ({series.index[inside][0].date()} to {series.index[inside][-1].date()}) | "
                     + " | ".join(cells) + " |")
    lines += ["", "## By year", "", "| Year | Strategy | Benchmark |", "|---|---|---|"]
    theirs_by_year = yearly_returns(held, capital)
    lines += [f"| {y} | {v:.2%} | {theirs_by_year[y]:.2%} |"
              for y, v in yearly_returns(equity, capital).items()]

    if convention.sampling == "daily":
        lines += ["", "## Over longer holdings", "",
                  "Every window of that length inside the run; windows overlap, so they are not independent.", "",
                  "| Held for | Windows | Beat the benchmark | Median gap | Worst gap | Worst yearly pace | Median yearly pace |",
                  "|---|---|---|---|---|---|---|"]
        for years in (1, 3, 5):
            found = rolling_windows(equity, held, years, convention.periods_per_year)
            if found:
                lines.append(
                    f"| {years} year{'s' if years > 1 else ''} | {found['windows']} | {found['beat']:.0%} | "
                    f"{found['median_gap']:+.1%} | {found['worst_gap']:+.1%} | {found['worst_pace']:+.1%} | "
                    f"{found['median_pace']:+.1%} |")
    values = np.concatenate([[capital], equity.to_numpy(float)])
    if convention.sampling != "daily":
        raise ResearchError("evaluation needs daily figures")
    returns = values[1:] / values[:-1] - 1
    trials = [t for t in read_lines(repo_root / research.ledger)
              if t["strategy_id"] == contract["strategy_id"]
              and t["periods_per_year"] == convention.periods_per_year]
    sharpes = [t["sharpe_per_period"] for t in trials if t["sharpe_per_period"] is not None]
    deflated = deflated_sharpe(returns, sharpes)
    chance = deflated["probability"]
    spread = bootstrap(returns, protocol.bootstrap, convention.periods_per_year)
    lines += ["", "## How far to trust it", "",
              f"- Runs logged for this strategy (all settings, costs and periods): {len(trials)}",
              "- Deflated Sharpe ratio (chance the edge over zero is more than the luck of "
              f"{deflated['trials']} tries): {'-' if chance is None else f'{chance:.1%}'}",
              f"- Re-sampled yearly return, 5th / 50th / 95th percentile: "
              + " / ".join(f"{v:.2%}" for v in spread["annual_return"]),
              f"- Re-sampled worst drawdown, 5th / 50th / 95th percentile: "
              + " / ".join(f"{v:.2%}" for v in spread["max_drawdown"]),
              f"- Re-sampling: {protocol.bootstrap.samples} samples of {protocol.bootstrap.block_days}-day "
              f"blocks, seed {protocol.bootstrap.seed}",
              "- The deflated Sharpe uses the Sharpe ratio without the cash rate, and counts only logged runs",
              "- Not built: sensitivity to nearby settings, walk-forward", ""]
    text = "\n".join(lines)
    (folder / "evaluation.md").write_text(text, encoding="utf-8")
    return text
