# src/quantforge/backtesting/report.py
"""
The comparison with the paper and the written report. The report holds no clock
time or machine path: the same run writes the same bytes.
"""

from __future__ import annotations

from quantforge.backtesting.contract import StrategyContract, param_value
from quantforge.backtesting.experiment import ExperimentConfig
from quantforge.backtesting.metrics import Convention

FEW_TRADES = 30
_PERCENT_METRICS = ("annual_return", "volatility", "max_drawdown")
_NAMES = {"annual_return": "Yearly return", "volatility": "Volatility",
          "sharpe_ratio": "Sharpe ratio", "max_drawdown": "Worst drawdown"}


def shown(value: float | None, metric: str) -> str:
    if value is None:
        return "-"
    return f"{value:.2%}" if metric in _PERCENT_METRICS else f"{value:.2f}"


def compare(
    contract: StrategyContract, config: ExperimentConfig, convention: Convention,
    paper_case: dict[str, dict], first: str, last: str,
) -> list[dict]:
    """
    Each paper figure beside the run with the paper's costs and own timing, for
    exactly the paper's months or not judged at all. `paper_case` maps a period
    to that run's figures.
    """
    rows = []
    for target in contract.paper_results:
        ours = paper_case.get(target.metric)
        theirs = param_value(target.value)
        reasons = []
        if contract.variant != "base":
            reasons.append("this variant adds a rule the paper does not have")
        if config.data_fidelity != "paper_source":
            reasons.append("stand-in data")
        if config.fill_mode not in (None, contract.fill.mode):
            reasons.append("not the paper's fill timing")
        if (first, last) != (target.period_start, target.period_end):
            reasons.append(f"paper covers {target.period_start} to {target.period_end}, run {first} to {last}")
        difference = None if ours is None else ours - theirs
        allowed = convention.tolerance.get(target.metric)
        if reasons:
            verdict = "not comparable: " + "; ".join(reasons)
        elif difference is None:
            verdict = "no figure"
        elif allowed is None:
            verdict = "no tolerance agreed"
        else:
            limit = allowed / 100 if target.metric in _PERCENT_METRICS else allowed
            verdict = "PASS" if abs(difference) <= limit + 1e-12 else "FAIL"
        rows.append({"metric": target.metric, "subject": target.subject, "source": target.source_ref,
                     "period": f"{target.period_start} to {target.period_end}",
                     "paper": theirs, "backtest": ours, "difference": difference, "verdict": verdict})
    return rows


def comparison_table(rows: list[dict]) -> str:
    if not rows:
        return "The contract lists no paper figures."
    lines = ["| Figure | Paper period | Paper | Backtest (paper's costs) | Difference | Verdict |",
             "|---|---|---|---|---|---|"]
    for r in rows:
        gap = "-" if r["difference"] is None else (
            f"{r['difference'] * 100:+.2f} pts" if r["metric"] in _PERCENT_METRICS else f"{r['difference']:+.2f}")
        lines.append(f"| {_NAMES[r['metric']]} ({r['source']}) | {r['period']} | {shown(r['paper'], r['metric'])} "
                     f"| {shown(r['backtest'], r['metric'])} | {gap} | {r['verdict']} |")
    return "\n".join(lines)


def _pct(value: float | None) -> str:
    return "-" if value is None else f"{value:.1%}"


def _results_table(cases: dict[str, dict], labels: dict[str, str]) -> str:
    keys = list(cases)
    lines = ["| | " + " | ".join(labels[k] for k in keys) + " |", "|---" * (len(keys) + 1) + "|"]
    rows = [(name, lambda c, m=metric: shown(c[m], m)) for metric, name in _NAMES.items()]
    rows += [
        ("Positions closed", lambda c: str(c["positions_closed"])),
        ("Winners", lambda c: _pct(c["win_rate"])),
        ("Average winner (price move)", lambda c: _pct(c["average_winning_move"])),
        ("Average loser (price move)", lambda c: _pct(c["average_losing_move"])),
        ("Average bars held", lambda c: "-" if c["average_bars_held"] is None else f"{c['average_bars_held']:.0f}"),
        ("Average invested", lambda c: _pct(c["average_invested"])),
        ("Most invested", lambda c: _pct(c["most_invested"])),
        ("Traded per year (x capital)", lambda c: f"{c['turnover_per_year']:.1f}"),
        ("Costs paid", lambda c: f"{c['costs_paid']:,.0f}"),
        ("Final equity", lambda c: f"{c['final_equity']:,.0f}"),
    ]
    lines += ["| " + name + " | " + " | ".join(show(cases[k]) for k in keys) + " |" for name, show in rows]
    return "\n".join(lines)


def write_report(
    *, contract: StrategyContract, config: ExperimentConfig, convention: Convention,
    cost_text: dict[str, str], cases: dict[str, dict], labels: dict[str, str],
    comparison: list[dict], flags: list[str], checks: list[str], fingerprint: str,
    hashes: dict[str, str], engine_version: str, first: str, last: str,
) -> str:
    main = next(k for k in cases if k.endswith("/chosen"))
    choices = [f"Fill: {config.fill_mode or contract.fill.mode}", f"Missing bars: {config.missing_bars}",
               f"Held asset without a price: {config.held_without_price}",
               f"Trailing stop start (delayed fills): {config.stop_start or 'not needed'}",
               f"Annual cash rate to bar rate: {config.rate_conversion or 'not needed'}",
               f"Data: {config.data_fidelity}"]
    choices += [f"{d.text} (decided by {d.decided_by})" for d in contract.decisions]
    exits = cases[main]["exits_by_reason"]
    parts = [
        f"# Backtest report: {contract.title}",
        f"{config.experiment_id}: {first} to {last}, {config.starting_capital:,.0f} {config.currency}",
        "\n".join(f"**{flag}**" for flag in flags),
        "## Results", _results_table(cases, labels),
        "## Against the paper", comparison_table(comparison),
        "## Costs",
        f"- The paper's assumption: {cost_text['paper']}\n- Your choice for this run: {cost_text['chosen']}",
        "## Why positions closed (your costs, main timing)",
        "\n".join(f"- {k}: {v}" for k, v in exits.items()) or "No position was closed.",
        "## Choices and decisions behind this run", "\n".join(f"- {c}" for c in choices),
        "## Checks and warnings", "\n".join(f"- {c}" for c in checks),
        "## How figures are computed",
        f"{config.metric_convention}: {convention.sampling} returns, {convention.periods_per_year} a year, "
        f"Sharpe = {convention.sharpe.replace('_', ' ')}. {convention.source}",
        "## Reproducing this run",
        f"- Fingerprint: {fingerprint}\n- Engine: {engine_version}\n- Contract: {contract.contract_id} "
        f"version {contract.contract_version}\n" + "\n".join(f"- Data {d}: {h}" for d, h in sorted(hashes.items())),
    ]
    return "\n\n".join(p for p in parts if p) + "\n"
