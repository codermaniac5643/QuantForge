# src/quantforge/backtesting/checker.py
"""
Deterministic contract checks (no LLM, no market data).

Errors make a contract INVALID. The checks prove the contract points at the
approved spec it was written from, that every number appears in a cited rule or
decision, and that no trading rule of the spec was silently left out. They do
not prove a number is used in the right role: a person still compares the
contract with the rules (`quantforge backtest contract show`).
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

from quantforge.backtesting.catalogue import INDICATORS, INTRADAY_INDICATORS, SIZING
from quantforge.backtesting.contract import (
    CONVENTION_OF_KIND, Percent, Param, RiskStop, StrategyContract, TrailingStop, param_value,
)
from quantforge.strategy.defaults import (
    is_entry_stop, load_default_risk_pct, load_default_touch_risk_pct,
)

DEFAULT_RISK_CONFIG = Path("config/strategy.json")

# Rules in these spec pillars must each be used by the contract or excused.
TRADING_PILLARS = (
    "market_regime", "market_eligibility", "entry_signal", "exit",
    "position_sizing", "risk_management", "portfolio",
)


class ContractState(str, Enum):
    INVALID = "INVALID"
    REQUIRES_CLARIFICATION = "REQUIRES_CLARIFICATION"
    REQUIRES_IMPLEMENTATION = "REQUIRES_IMPLEMENTATION"
    READY = "READY"


@dataclass
class CheckReport:
    errors: list[str] = field(default_factory=list)
    clarifications: list[str] = field(default_factory=list)
    missing_capabilities: list[str] = field(default_factory=list)
    warmup_bars: int | None = None

    @property
    def state(self) -> ContractState:
        if self.errors:
            return ContractState.INVALID
        if self.clarifications:
            return ContractState.REQUIRES_CLARIFICATION
        if self.missing_capabilities:
            return ContractState.REQUIRES_IMPLEMENTATION
        return ContractState.READY


def spec_hash(spec: dict) -> str:
    """Hash of the parts of a spec a contract depends on."""
    body = {k: spec.get(k) for k in ("pillars", "modifications")}
    text = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def cited(contract: StrategyContract) -> Iterator[tuple[str, list[str], dict[str, Param]]]:
    """Every element of a contract as (where, sources, numbers)."""
    count = {"count": contract.universe.count} if contract.universe.count is not None else {}
    yield "universe", contract.universe.sources, count
    yield "data", contract.data.sources, {}
    for name, ind in contract.indicators.items():
        yield f"indicators.{name}", ind.sources, ind.params
    for side_name, side in (("long", contract.long), ("short", contract.short)):
        if side:
            yield f"{side_name}.entry", side.entry.sources, {}
            if side.exit:
                yield f"{side_name}.exit", side.exit.sources, {}
    for i, stop in enumerate(contract.stops):
        numbers = {}
        if isinstance(stop, RiskStop):
            numbers = {"risk": stop.risk}
            if stop.touch_risk is not None:
                numbers["touch_risk"] = stop.touch_risk
        yield f"stops[{i}]", stop.sources, numbers
    yield "fill", contract.fill.sources, {}
    yield "schedule", contract.schedule.sources, {}
    yield "sizing", contract.sizing.sources, contract.sizing.params
    if contract.session:
        yield "session", contract.session.sources, {}
    for i, limit in enumerate(contract.limits):
        yield f"limits[{i}]", limit.sources, limit.params
    yield "cash", contract.cash.sources, {}
    yield "costs", contract.costs.sources, contract.costs.params
    for i, tie in enumerate(contract.ties):
        yield f"ties[{i}]", tie.sources, {}
    for i, convention in enumerate(contract.conventions):
        yield f"conventions[{i}]", convention.sources, {}


def _states_number(text: str, param: Param) -> bool:
    percent = isinstance(param, Percent)
    number = param.percent if percent else param
    digits = re.escape(f"{number:g}")
    tail = r"\s*%" if percent else r"(?!\d|\.\d|\s*%)"
    return bool(re.search(rf"(?<![\d.]){digits}{tail}", text.replace(",", " ")))


def _rule_text(rule: dict) -> str:
    return " ".join(str(rule.get(k) or "") for k in ("description", "formula", "notes"))


def check_contract(
    contract: StrategyContract, spec: dict, spec_status: str, repo_root: Path,
) -> CheckReport:
    report = CheckReport()
    err = report.errors.append

    # --- The contract belongs to this approved spec, unchanged ---
    # A variant contract is written on the approved base spec and marks what
    # QuantForge adds, so every contract pins a base spec.
    for key, expected in (("strategy_id", contract.strategy_id), ("paper_id", contract.paper_id),
                          ("version", contract.spec_version), ("variant", "base")):
        if str(spec.get(key)) != str(expected):
            err(f"spec {key} is {spec.get(key)!r}, contract expects {str(expected)!r}")
    if spec_status != "approved":
        err(f"spec is {spec_status!r}; only an approved spec may be backtested")
    if spec_hash(spec) != contract.spec_sha256:
        err("the spec's rules differ from the ones this contract was written from")

    rules = {
        r["rule_id"]: (pillar, r)
        for pillar, data in (spec.get("pillars") or {}).items()
        for r in data.get("rules") or []
    }
    decisions = {d.id: d for d in contract.decisions}
    if len(decisions) != len(contract.decisions):
        err("decision ids are not unique")
    for d in contract.decisions:
        if not (repo_root / d.recorded_in).is_file():
            err(f"decision {d.id}: file {d.recorded_in} does not exist")

    # --- Sources exist and numbers come from them ---
    used: set[str] = set()
    for where, sources, numbers in cited(contract):
        texts = []
        for source in sources:
            kind, _, key = source.partition(":")
            if kind == "spec":
                if key not in rules:
                    err(f"{where}: {source} is not a base rule of the spec")
                    continue
                used.add(key)
                texts.append(_rule_text(rules[key][1]))
            elif kind == "decision":
                if key not in decisions:
                    err(f"{where}: {source} is not listed under decisions")
                    continue
                texts.append(decisions[key].text)
                if decisions[key].status == "proposed":
                    note = f"decision {key} is not yet accepted: {decisions[key].text}"
                    if note not in report.clarifications:
                        report.clarifications.append(note)
            elif contract.variant == "base":
                err(f"{where}: 'quantforge_added' is not allowed in a base contract")
        added = contract.variant != "base" and "quantforge_added" in sources
        if added and "risk" in numbers:
            _check_default_risk(numbers, where, rules, repo_root, report)
            numbers = {}
        for name, param in numbers.items():
            if not any(_states_number(t, param) for t in texts):
                shown = f"{param.percent:g}%" if isinstance(param, Percent) else f"{param:g}"
                err(f"{where}.{name}: {shown} is not stated in any cited rule or decision")

    # --- Coverage: no trading rule silently dropped ---
    excused = {n.rule_id for n in contract.not_used}
    for rid in sorted(excused):
        if rid not in rules:
            err(f"not_used: {rid} is not a base rule of the spec")
        elif rid in used:
            err(f"not_used: {rid} is also cited by the contract")
    dropped = [rid for rid, (pillar, _) in rules.items()
               if pillar in TRADING_PILLARS and rid not in used | excused]
    if dropped:
        err(f"spec rules neither used nor listed under not_used: {', '.join(dropped)}")

    _check_paper_results(contract, spec, report)
    _check_wiring(contract, report)
    _check_ties(contract, report)
    return report


def _check_paper_results(contract: StrategyContract, spec: dict, report: CheckReport) -> None:
    """Every figure to compare against is one the approved spec reports."""
    reported = spec.get("reported_results") or []
    for i, target in enumerate(contract.paper_results):
        percent = isinstance(target.value, Percent)
        number = target.value.percent if percent else target.value
        found = False
        for item in reported:
            text = str(item.get("value", "")).replace(",", "").strip()
            match = re.fullmatch(r"-?(\d+(?:\.\d+)?)\s*(%?)", text)
            if (match and item.get("subject") == target.subject
                    and item.get("source_ref") == target.source_ref
                    and bool(match.group(2)) == percent and abs(float(match.group(1)) - number) < 1e-9):
                found = True
        if not found:
            report.errors.append(
                f"paper_results[{i}]: the spec reports no {target.metric} of {number:g}"
                f"{'%' if percent else ''} for {target.subject!r} at {target.source_ref}")


def _check_default_risk(
    numbers: dict, where: str, rules: dict, repo_root: Path, report: CheckReport,
) -> None:
    """QuantForge's own risk stop: the configured figures, and only where the paper has none."""
    loaders = {"risk": load_default_risk_pct, "touch_risk": load_default_touch_risk_pct}
    for name, param in numbers.items():
        try:
            configured = loaders[name](repo_root / DEFAULT_RISK_CONFIG)
        except (OSError, ValueError) as e:
            report.errors.append(f"{where}.{name}: cannot read the default risk: {e}")
            continue
        if abs(param_value(param) * 100 - configured) > 1e-9:
            report.errors.append(f"{where}.{name}: the configured default is {configured:g}%")
    protected = any(pillar == "risk_management" for pillar, _ in rules.values()) or any(
        pillar in ("exit", "position_sizing", "entry_signal")
        and is_entry_stop(f"{r.get('description', '')} {r.get('notes') or ''}")
        for pillar, r in rules.values())
    if protected:
        report.errors.append(f"{where}: the paper has risk management of its own; no default applies")


def _check_wiring(contract: StrategyContract, report: CheckReport) -> None:
    """Every series reference resolves, capabilities exist, warmup is known."""
    err = report.errors.append
    missing = report.missing_capabilities
    need: dict[str, int | None] = {name: 1 for name in contract.data.fields}
    clash = set(need) & set(contract.indicators)
    if clash:
        err(f"indicator names repeat data fields: {sorted(clash)}")

    def resolve(name: str, trail: tuple[str, ...], where: str) -> int | None:
        if name in need:
            return need[name]
        ind = contract.indicators.get(name)
        if ind is None:
            err(f"{where}: unknown series {name!r}")
            return None
        if name in trail:
            err(f"indicators form a loop: {' -> '.join(trail + (name,))}")
            return None
        inputs = [resolve(i, trail + (name,), f"indicators.{name}") for i in ind.inputs]
        cap = (INTRADAY_INDICATORS if contract.bar == "1min" else INDICATORS).get(ind.kind)
        result = None
        if cap is None:
            if f"indicator {ind.kind}" not in missing:
                missing.append(f"indicator {ind.kind}")
        else:
            if len(ind.inputs) != cap.inputs:
                err(f"indicators.{name}: {ind.kind} takes {cap.inputs} input(s)")
            elif set(ind.params) != set(cap.params):
                err(f"indicators.{name}: {ind.kind} takes parameters {list(cap.params)}")
            else:
                values = {k: param_value(v) for k, v in ind.params.items()}
                period = values.get("period")
                if period is not None and (period < 1 or period != int(period)):
                    err(f"indicators.{name}: period must be a whole number of at least 1")
                elif all(n is not None for n in inputs):
                    result = cap.warmup(max(inputs, default=1), values)
            if not cap.implemented and f"indicator {ind.kind}" not in missing:
                missing.append(f"indicator {ind.kind}")
        need[name] = result
        return result

    if (contract.bar == "1min") != (contract.sizing.kind == "volatility_target"):
        err("volatility_target sizing and 1min bars go together")
    totals = [resolve(name, (), "indicators") for name in contract.indicators]
    for side_name, side in (("long", contract.long), ("short", contract.short)):
        for rule_name in ("entry", "exit"):
            rule = getattr(side, rule_name) if side else None
            if rule:
                for ref in rule.when.refs():
                    found = resolve(ref.ref, (), f"{side_name}.{rule_name}")
                    crossing = int(rule.when.op.startswith("cross"))
                    totals.append(None if found is None else found + ref.lag + crossing)
    for i, stop in enumerate(contract.stops):
        if isinstance(stop, TrailingStop):
            totals.append(resolve(stop.level, (), f"stops[{i}]"))
        if getattr(contract, stop.side) is None:
            err(f"stops[{i}]: there is no {stop.side} side")
    for name, side in (("long", contract.long), ("short", contract.short)):
        if side and side.exit is None and not any(s.side == name for s in contract.stops):
            err(f"{name}: positions have no exit rule and no stop")

    method = SIZING.get(contract.sizing.kind)
    if method is None:
        missing.append(f"sizing {contract.sizing.kind}")
    else:
        if set(contract.sizing.params) != set(method.params):
            err(f"sizing: {contract.sizing.kind} takes parameters {list(method.params)}")
        if method.needs_volatility != bool(contract.sizing.volatility):
            err(f"sizing: {contract.sizing.kind} "
                f"{'needs' if method.needs_volatility else 'takes no'} volatility series")
        if not method.implemented:
            missing.append(f"sizing {contract.sizing.kind}")
    if contract.sizing.volatility:
        totals.append(resolve(contract.sizing.volatility, (), "sizing"))

    if totals and all(t is not None for t in totals):
        report.warmup_bars = max(totals)


_TIE_QUESTIONS = {
    "entry_exit_equality": "nothing says what happens when both sides are exactly equal",
    "stop_equality": "nothing says what happens when the close equals the stop",
    "risk_stop_equality": "nothing says what happens when the close equals the capital-at-risk stop",
}


def open_ties(contract: StrategyContract) -> list[str]:
    """Tie cases these rules raise that the contract does not answer."""
    raised: list[str] = []
    for side in (contract.long, contract.short):
        if side and side.exit:
            entry, leave = side.entry.when, side.exit.when
            if {entry.op, leave.op} == {"gt", "lt"} and entry.args == leave.args:
                raised.append("entry_exit_equality")
    if any(isinstance(s, TrailingStop) for s in contract.stops):
        raised.append("stop_equality")
    if any(isinstance(s, RiskStop) for s in contract.stops):
        raised.append("risk_stop_equality")
    stated = {t.case for t in contract.ties}
    return [case for case in dict.fromkeys(raised) if case not in stated]


_CONVENTION_QUESTIONS = {
    "ema_start": "nothing says how the exponential moving average starts",
    "volatility_divisor": "nothing says which standard deviation formula measures volatility",
}


def open_conventions(contract: StrategyContract) -> list[str]:
    """Calculation conventions the contract's indicators raise but do not state."""
    raised = [CONVENTION_OF_KIND[i.kind] for i in contract.indicators.values()
              if i.kind in CONVENTION_OF_KIND]
    stated = {c.case for c in contract.conventions}
    return [case for case in dict.fromkeys(raised) if case not in stated]


def _check_ties(contract: StrategyContract, report: CheckReport) -> None:
    """A case the rules do not decide waits for the user's choice."""
    report.clarifications += [_TIE_QUESTIONS[case] for case in open_ties(contract)]
    report.clarifications += [_CONVENTION_QUESTIONS[case] for case in open_conventions(contract)]
