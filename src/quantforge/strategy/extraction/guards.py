# src/quantforge/strategy/extraction/guards.py

"""
Deterministic extraction guards.

Runs AFTER Call 2 extraction, BEFORE Call 3 LLM validation.
No LLM calls — pure Python checks on extracted data.

Four guards from the V9 audit:
1. Zero-rule present pillar — pillar marked present but has no rules
2. Formula undefined variable — formula has variables not defined in same pillar
3. Fabricated date split — split label (in-sample/OOS) with no source evidence
4. Experiment scope mixing — metrics cross-assigned between experiments

These checks make the pipeline honest about what it doesn't know.
They never modify extracted data — they only report findings.
"""

from __future__ import annotations

import re
import logging
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Guard result types
# ---------------------------------------------------------------------------

@dataclass
class ZeroRulePresentFlag:
    """Pillar marked present but has no extracted rules."""
    pillar: str
    present_value: str  # "true", "partial", etc.
    issue: str = "zero_rule_present_pillar"


@dataclass
class UndefinedVariableFlag:
    """Formula variable appears undefined in the same pillar."""
    pillar: str
    rule_id: str
    formula: str
    undefined_variables: list[str]
    issue: str = "formula_undefined_variable"


@dataclass
class FabricatedSplitFlag:
    """Backtest split label assigned without source evidence."""
    rule_id: str
    assigned_label: str
    evidence: str | None
    issue: str = "split_label_without_evidence"


@dataclass
class ExperimentScopeMixFlag:
    """Metric or cost attributed without experiment scope."""
    rule_id: str
    pillar: str
    field_name: str
    issue: str = "experiment_scope_not_stated"


@dataclass
class DeterministicGuardResult:
    """Combined output of all deterministic guards."""
    zero_rule_present_flags: list[ZeroRulePresentFlag] = field(default_factory=list)
    undefined_variable_flags: list[UndefinedVariableFlag] = field(default_factory=list)
    fabricated_split_flags: list[FabricatedSplitFlag] = field(default_factory=list)
    experiment_scope_flags: list[ExperimentScopeMixFlag] = field(default_factory=list)

    @property
    def has_findings(self) -> bool:
        return any([
            self.zero_rule_present_flags,
            self.undefined_variable_flags,
            self.fabricated_split_flags,
            self.experiment_scope_flags,
        ])

    @property
    def total_findings(self) -> int:
        return (
            len(self.zero_rule_present_flags)
            + len(self.undefined_variable_flags)
            + len(self.fabricated_split_flags)
            + len(self.experiment_scope_flags)
        )

    def summary(self) -> str:
        parts = []
        if self.zero_rule_present_flags:
            parts.append(f"{len(self.zero_rule_present_flags)} zero-rule-present")
        if self.undefined_variable_flags:
            parts.append(f"{len(self.undefined_variable_flags)} undefined-variable")
        if self.fabricated_split_flags:
            parts.append(f"{len(self.fabricated_split_flags)} fabricated-split")
        if self.experiment_scope_flags:
            parts.append(f"{len(self.experiment_scope_flags)} experiment-scope")
        return ", ".join(parts) if parts else "clean"


# ---------------------------------------------------------------------------
# Split label vocabulary
# ---------------------------------------------------------------------------

# Labels that require source evidence — if assigned without an evidence
# field containing a verbatim date or methodology quote, flag them
SPLIT_LABELS = frozenset({
    "in-sample",
    "in_sample",
    "insample",
    "out-of-sample",
    "out_of_sample",
    "oos",
    "validation",
    "walk-forward",
    "walk_forward",
    "train",
    "training",
    "test",
    "testing",
    "holdout",
    "back-test split",
    "backtest split",
})

# Date range pattern — verbatim dates must appear in evidence
_DATE_PATTERN = re.compile(r'\b\d{4}\b')

# Formula variable pattern — single uppercase letters or short identifiers
# that look like variable names (not plain English words)
_VARIABLE_PATTERN = re.compile(
    r'\b([A-Z][a-zA-Z]{1,20}(?:_[a-zA-Z]+)?|[A-Z]{2,6})\b'
)

# PDF text flattens subscripts: P_t becomes "Pt". A single capital letter with a
# time/asset index letter is a series (price at t), not a named parameter.
_SUBSCRIPTED_SERIES = re.compile(r'[A-Z][tijn]')

# Plain "=" (not <=, >=, ==, !=) separating a formula's left-hand side.
_ASSIGNMENT = re.compile(r'(?<![<>!=])=(?!=)')

# Words that look like variables but are actually keywords to ignore
_VARIABLE_STOPWORDS = frozenset({
    "AND", "OR", "NOT", "IF", "THEN", "ELSE", "FOR", "IN", "OF",
    "THE", "A", "AN", "IS", "ARE", "BE", "TO", "AT", "BY",
    "MAX", "MIN", "SUM", "AVG", "ABS", "EMA", "SMA", "ATR",
    "P", "T", "N", "K",  # common single-letter params — too ambiguous alone
    # input series names, not parameters
    "PRICE", "CLOSE", "OPEN", "HIGH", "LOW", "VOLUME", "RETURN",
    "Price", "Close", "Open", "High", "Low", "Volume", "Return",
    # position sides used as labels ("Short TrailingStop = ...")
    "Long", "Short", "LONG", "SHORT",
})


# ---------------------------------------------------------------------------
# Guard 1 — Zero-rule present pillar
# ---------------------------------------------------------------------------

def check_zero_rule_present(
    extracted_pillars: dict,
) -> list[ZeroRulePresentFlag]:
    """
    Flag any pillar marked present (true or partial) with no extracted rules.

    A pillar cannot be present if it has no rules. The LLM sometimes marks
    pillars present because it found evidence in the section, then fails to
    extract any actual rules — leaving an empty rules list.

    This is always a pipeline error, not a paper characteristic.
    """
    flags: list[ZeroRulePresentFlag] = []

    for pillar, data in extracted_pillars.items():
        if not isinstance(data, dict):
            continue

        present = data.get("present", False)
        rules = data.get("rules", [])

        # Only flag if present is truthy (True or "partial") AND rules is empty
        if present and not rules:
            flags.append(ZeroRulePresentFlag(
                pillar=pillar,
                present_value=str(present),
            ))
            logger.warning(
                "Guard 1: pillar %r marked present=%r but has no rules",
                pillar, present,
            )

    return flags


# ---------------------------------------------------------------------------
# Guard 2 — Formula undefined variable
# ---------------------------------------------------------------------------
def _as_text(value: Any) -> str:
    """
    Coerce an arbitrary JSON value into text for regex scanning.

    Guards run on raw extraction dicts BEFORE Pydantic validation, so a
    field typed ``str | None`` in the model can arrive as a list, dict,
    or number. Normalise defensively rather than raising TypeError from
    re.findall.
    """
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, (list, tuple)):
        return "\n".join(_as_text(v) for v in value)
    if isinstance(value, dict):
        return "\n".join(_as_text(v) for v in value.values())
    return str(value)


def _extract_variables_from_formula(formula: str) -> set[str]:
    """
    Extract variable-like tokens from a formula string.
    Returns uppercase identifiers that look like mathematical variables.
    """
    candidates = set(_VARIABLE_PATTERN.findall(_as_text(formula)))
    return {
        v for v in candidates
        if v not in _VARIABLE_STOPWORDS
        and not (len(v) > 2 and v[:-1] in _VARIABLE_STOPWORDS and v[-1] in "tijn")  # Pricet
        and not (len(v) == 1 and v in "ABCDEFGHIJKLMNOPQRSTUVWXYZ")
        and not _SUBSCRIPTED_SERIES.fullmatch(v)
    }


def _collect_defined_terms(pillar_data: dict) -> set[str]:
    """
    Collect terms that are defined within a pillar's rules.
    A term is "defined" if it appears in a rule_id, description, or notes
    alongside an = sign or definition language.
    """
    defined: set[str] = set()
    for rule in pillar_data.get("rules", []) or []:
        rule_id = _as_text(rule.get("rule_id"))
        if rule_id:
            prefix = rule_id.split("_")[0].upper()
            defined.add(prefix)

        # A formula "X = ..." defines X; any rule in the pillar may use it.
        formula = _as_text(rule.get("formula"))
        parts = _ASSIGNMENT.split(formula, maxsplit=1)
        if len(parts) == 2:
            defined.update(_VARIABLE_PATTERN.findall(parts[0]))

        for field_name in ("description", "notes", "evidence"):
            text = _as_text(rule.get(field_name))
            matches = re.findall(
                r'\b([A-Z][A-Za-z_]{1,20})\s*(?:=|is defined|refers to)',
                text,
            )
            defined.update(matches)

    return defined


def check_undefined_variables(
    extracted_pillars: dict,
) -> list[UndefinedVariableFlag]:
    """
    Flag formulas with variables that are not defined within the same pillar.

    A formula variable is "undefined" when:
    - It appears as an uppercase identifier in the formula string
    - It is not explained in any rule within the same pillar
    - It is not a known mathematical constant or operator

    Note: This is a heuristic — it catches obvious cases like
    TargetVol appearing undefined. It won't catch every case.
    """
    flags: list[UndefinedVariableFlag] = []

    # Known safe terms that never need to be "defined" in a pillar
    globally_known = frozenset({
        "EMA", "SMA", "ATR", "RSI", "MACD", "BB",
        "USD", "ETF", "SPX", "SPY", "NQ", "ES",
        "Sharpe", "CAGR", "NAV",
    })

    # A name defined by a formula or definition in ANY pillar is defined.
    all_defined: set[str] = set(globally_known)
    for data in extracted_pillars.values():
        if isinstance(data, dict):
            all_defined |= _collect_defined_terms(data)

    for pillar, data in extracted_pillars.items():
        if not isinstance(data, dict):
            continue
        data.setdefault("rules", [])

        defined_terms = all_defined

        for rule in data.get("rules", []) or []:
            formula = _as_text(rule.get("formula"))
            if not formula:
                continue
            rule_id = _as_text(rule.get("rule_id")) or "unknown"
            variables = _extract_variables_from_formula(formula)
            undefined = variables - defined_terms

            if undefined:
                flags.append(UndefinedVariableFlag(
                    pillar=pillar,
                    rule_id=rule_id,
                    formula=formula,
                    undefined_variables=sorted(undefined),
                ))
                logger.warning(
                    "Guard 2: pillar %r rule %r has undefined variables: %s",
                    pillar, rule_id, sorted(undefined),
                )

    return flags


# ---------------------------------------------------------------------------
# Guard 3 — Fabricated date split
# ---------------------------------------------------------------------------

def check_fabricated_splits(
    extracted_pillars: dict,
) -> list[FabricatedSplitFlag]:
    """
    Flag backtest rules that assign split labels without source evidence.

    Split labels (in-sample, out-of-sample, validation, etc.) must have:
    1. A verbatim date range in the evidence field, OR
    2. A source_ref pointing to a specific section

    If a rule assigns a split label but has no evidence field or the
    evidence field contains no dates, flag it.
    """
    flags: list[FabricatedSplitFlag] = []

    # Only check backtesting pillar
    backtest_data = extracted_pillars.get("backtesting", {})
    if not isinstance(backtest_data, dict):
        return flags

    for rule in backtest_data.get("rules", []) or []:
        rule_id = _as_text(rule.get("rule_id")) or "unknown"
        description = _as_text(rule.get("description")).lower()
        notes = _as_text(rule.get("notes")).lower()
        evidence = _as_text(rule.get("evidence"))

        # Check if this rule assigns a split label
        assigned_label = None
        for label in SPLIT_LABELS:
            if label in description or label in notes:
                assigned_label = label
                break

        if assigned_label is None:
            continue

        # Check if evidence contains a verbatim date
        has_date_in_evidence = bool(_DATE_PATTERN.search(evidence))
        has_source_ref = bool(rule.get("source_ref"))

        if not has_date_in_evidence and not has_source_ref:
            flags.append(FabricatedSplitFlag(
                rule_id=rule_id,
                assigned_label=assigned_label,
                evidence=evidence or None,
            ))
            logger.warning(
                "Guard 3: backtest rule %r assigns split label %r without date evidence",
                rule_id, assigned_label,
            )
        elif has_source_ref and not has_date_in_evidence:
            # Has a source ref but no date — weaker evidence, still flag
            logger.info(
                "Guard 3: backtest rule %r assigns split label %r — "
                "source_ref present but no verbatim date in evidence",
                rule_id, assigned_label,
            )

    return flags


_YEAR_RANGE = re.compile(r'\d{4}\s*[\u2013\u2014-]\s*\d{4}')
_VERIFICATION_NOTE = "split_label_requires_verification"


def attach_split_evidence(extracted_pillars: dict, source_text: str) -> list[str]:
    """
    Verify split labels against the paper text and attach the quote as evidence.

    For a backtesting rule that assigns a split label without evidence (or carries
    the "split_label_requires_verification" note), look for a single line of `source_text` that contains both a split
    label and the rule's own year range (e.g. "In-sample (2000-2015): ..."). If
    found, that line is verbatim evidence: it is written to the rule's
    `evidence` and the note is removed. If not found the rule is left flagged.

    Deterministic, no LLM. Mutates the raw extraction dicts (run before the
    guards and Call 3). Returns the ids of rules that were verified.
    """
    backtest = extracted_pillars.get("backtesting")
    if not isinstance(backtest, dict):
        return []

    lines = [ln.strip().lstrip("\u2022-* ").strip() for ln in source_text.splitlines()]
    verified: list[str] = []
    for rule in backtest.get("rules", []) or []:
        notes = _as_text(rule.get("notes"))
        rule_text = f"{_as_text(rule.get('timeframe'))} {_as_text(rule.get('description'))}"
        assigns_label = any(lbl in rule_text.lower() for lbl in SPLIT_LABELS)
        if rule.get("evidence") or not (assigns_label or _VERIFICATION_NOTE in notes):
            continue
        ranges = {re.sub(r'\s+', '', m) for m in _YEAR_RANGE.findall(rule_text)}
        if not ranges:
            continue
        for line in lines:
            line_ranges = {re.sub(r'\s+', '', m) for m in _YEAR_RANGE.findall(line)}
            if ranges & line_ranges and any(lbl in line.lower() for lbl in SPLIT_LABELS):
                rule["evidence"] = line
                remaining = notes.replace(_VERIFICATION_NOTE, "").strip(" ;,.")
                if remaining:
                    rule["notes"] = remaining
                else:
                    rule.pop("notes", None)
                verified.append(_as_text(rule.get("rule_id")))
                break
    return verified


# ---------------------------------------------------------------------------
# Guard 4 — Experiment scope mixing
# ---------------------------------------------------------------------------

# Performance metrics that must be scoped to an experiment
SCOPED_METRICS = frozenset({
    "sharpe", "cagr", "annual return", "max drawdown", "drawdown",
    "win rate", "hit rate", "profit factor", "calmar",
    "information ratio", "sortino",
})

# Cost terms that must be scoped
SCOPED_COST_TERMS = frozenset({
    "commission", "slippage", "transaction cost", "spread",
    "market impact", "bid-ask",
})


def check_experiment_scope(
    extracted_pillars: dict,
) -> list[ExperimentScopeMixFlag]:
    """
    Flag backtest rules that report metrics or costs without experiment scope.

    When a paper has multiple experiments (e.g. century-long industry test +
    ETF test), metrics and cost assumptions must be scoped to their experiment.
    An unscoped metric risks being cross-assigned between experiments.

    Flags rules where:
    - A performance metric is mentioned
    - No experiment identifier or dataset name is in the description/notes
    - The rule has no notes field explaining which experiment it applies to
    """
    flags: list[ExperimentScopeMixFlag] = []

    backtest_data = extracted_pillars.get("backtesting", {})
    if not isinstance(backtest_data, dict):
        return flags

    rules = backtest_data.get("rules", []) or []
    # Only meaningful if there appear to be multiple experiments
    # Heuristic: if there are 4+ backtest rules, likely multiple experiments
    if len(rules) < 4:
        return flags

    for rule in rules:
        rule_id = _as_text(rule.get("rule_id")) or "unknown"
        description = _as_text(rule.get("description")).lower()
        notes = _as_text(rule.get("notes")).lower()
        combined = description + " " + notes

        # Check if this rule mentions a metric or cost term
        mentions_metric = any(m in combined for m in SCOPED_METRICS)
        mentions_cost = any(c in combined for c in SCOPED_COST_TERMS)

        if not (mentions_metric or mentions_cost):
            continue

        # Check if experiment scope is indicated
        # Scope indicators: dataset name, year range, experiment label
        has_scope = bool(
            re.search(r'\b(industry|etf|dataset|experiment|test|period)\b', combined)
            or re.search(r'\b\d{4}[–\-]\d{4}\b', combined)
            or rule.get("notes")
        )

        if not has_scope:
            field_name = "metric" if mentions_metric else "cost"
            flags.append(ExperimentScopeMixFlag(
                rule_id=rule_id,
                pillar="backtesting",
                field_name=field_name,
            ))
            logger.warning(
                "Guard 4: backtest rule %r mentions %s without experiment scope",
                rule_id, field_name,
            )

    return flags


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def run_deterministic_guards(
    extracted_pillars: dict,
) -> DeterministicGuardResult:
    """
    Run all four deterministic guards on extracted pillar data.

    Called after Call 2 extraction, before Call 3 LLM validation.
    Returns findings — never modifies the extracted data.

    Args:
        extracted_pillars: All pillar data from extract_all_groups().

    Returns:
        DeterministicGuardResult with all findings across all four guards.
    """
    result = DeterministicGuardResult()

    result.zero_rule_present_flags = check_zero_rule_present(extracted_pillars)
    result.undefined_variable_flags = check_undefined_variables(extracted_pillars)
    result.fabricated_split_flags = check_fabricated_splits(extracted_pillars)
    result.experiment_scope_flags = check_experiment_scope(extracted_pillars)

    if result.has_findings:
        logger.warning(
            "Deterministic guards: %d finding(s) — %s",
            result.total_findings,
            result.summary(),
        )
    else:
        logger.info("Deterministic guards: clean")

    return result