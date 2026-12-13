# src/quantforge/strategy/extraction/postprocess.py

"""
Deterministic clean-up of extracted pillars (zero LLM cost).

Runs after Call 2 and before the guards and validation:

1. dedupe_pillars        — one canonical pillar per rule; no copies elsewhere
2. uniquify_rule_ids     — rule ids unique across the whole spec
3. find_missing_information / apply_missing_information
                         — record parameters and protocol details the paper
                           does not state (evidence-first: absent is recorded,
                           never filled)
4. fix_source_refs       — cite the section/page whose text contains the rule

Everything here works on the raw dicts produced by the extractor, before the
Pydantic models are built.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable
from typing import Any

from quantforge.strategy.defaults import is_entry_stop
from quantforge.strategy.extraction.guards import _as_text, check_undefined_variables

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 1. Cross-pillar de-duplication
# ---------------------------------------------------------------------------

# When the same rule appears in several pillars, the pillar earliest in this
# order keeps it: the universe lives in asset_selection (not backtesting), the
# trailing stop / bands in exit (not risk_management), and the leverage cap in
# position_sizing (not portfolio).
CANONICAL_ORDER = (
    "asset_selection", "entry_signal", "exit", "position_sizing",
    "market_regime", "market_eligibility", "portfolio",
    "risk_management", "backtesting",
)

# Rules without formulas are duplicates when their wording overlaps this much.
TEXT_DUPLICATE_JACCARD = 0.6
_MIN_FORMULA_CHARS = 5

_STOPWORDS = frozenset({
    "the", "and", "for", "are", "was", "that", "with", "from", "this", "have",
    "has", "its", "into", "each", "than", "then", "when", "which", "their",
    "all", "any", "not", "use", "used", "using", "per", "over", "upon",
})


def _words(text: str) -> set[str]:
    return {
        w for w in re.findall(r"[a-z0-9]+", text.lower())
        if len(w) > 2 and w not in _STOPWORDS
    }


_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f]")
_TRAILING_EQ_NO = re.compile(r"\(\d{1,3}\)\s*$")


def sanitize_formulas(all_pillars: dict, modifications: Iterable[dict] = ()) -> int:
    """
    Clean PDF glyph debris from formula strings: the big-parenthesis glyphs
    arrive as control characters (\x10 / \x11) and a trailing "(11)" is the
    paper's equation number, not part of the formula. Mutates; returns the
    number of formulas changed.
    """
    def clean(rule: dict) -> bool:
        f = rule.get("formula")
        if not isinstance(f, str):
            return False
        new = f.replace("\x10", "(").replace("\x11", ")")
        new = _CONTROL.sub("", new)
        new = _TRAILING_EQ_NO.sub("", new).rstrip()
        if new == f:
            return False
        rule["formula"] = new
        return True

    rules = [r for d in all_pillars.values() if isinstance(d, dict) for r in d.get("rules", []) or []]
    rules += [r for m in modifications if isinstance(m, dict) for r in m.get("rules", []) or []]
    return sum(clean(r) for r in rules if isinstance(r, dict))


# A run of four or more plain words is a sentence, not mathematics. Function
# names ("max(min(") and multi-line glyph debris never form such a run.
_PROSE_RUN = re.compile(r"\b[A-Za-z]+(?:\s+[a-z]+){3,}\b")
_LATEX_TEXT = re.compile(r"\\(?:text|mathrm|operatorname)\{[^{}]*\}")
# Only numbers, signs and a times sign; with money or percentages it is an example.
_ARITHMETIC_ONLY = re.compile(r"^[\d\s.,$%()+\-−*/=×x]*\d[\d\s.,$%()+\-−*/=×x]*$")


def demote_prose_formulas(all_pillars: dict, modifications: Iterable[dict] = ()) -> list[str]:
    """
    Move sentences, and worked examples made only of numbers, that the model
    put in "formula" into the rule's notes. Left in
    place, their words ("As", "The", "a") are read as undefined variables and
    recorded as information the paper does not state. Nothing is discarded.
    Mutates; returns the rule ids changed.
    """
    rules = [r for d in all_pillars.values() if isinstance(d, dict) for r in d.get("rules", []) or []]
    rules += [r for m in modifications if isinstance(m, dict) for r in m.get("rules", []) or []]
    changed: list[str] = []
    for rule in rules:
        if not isinstance(rule, dict):
            continue
        formula = _as_text(rule.get("formula"))
        if _PROSE_RUN.search(_LATEX_TEXT.sub(" ", formula)):
            label = "Paper wording: "
        elif "=" in formula and re.search(r"[$%]", formula) and _ARITHMETIC_ONLY.match(formula.strip()):
            label = "Worked example: "
        else:
            continue
        wording = label + " ".join(formula.split())
        existing = _as_text(rule.get("notes")).strip()
        rule["notes"] = f"{existing} {wording}".strip()
        rule["formula"] = None
        changed.append(str(rule.get("rule_id")))
    return changed


def _norm_formula(formula: Any) -> str:
    """Whitespace, case, minus-sign variants and trailing punctuation do not matter."""
    text = _as_text(formula)
    # LaTeX sizing commands, delimiters, and literal "\n" / "\t" escapes
    text = re.sub(r"\\(?:bigg?[lr]?|Bigg?[lr]?|left|right)(?![A-Za-z])", "", text)
    text = re.sub(r"\\[()\[\]]|\\[ntr]", "", text)
    text = _CONTROL.sub("", _TRAILING_EQ_NO.sub("", text.rstrip()))
    text = re.sub(r"[\s(){}\[\]]+", "", text).lower().replace("−", "-")   # grouping is cosmetic
    return text.rstrip(".,;")


# Words that turn a rule into its opposite or its complement.
_POLARITY_WORDS = frozenset({
    "not", "no", "never", "otherwise", "unless", "else", "below", "under", "without",
    "cash", "sell", "sold", "exit", "exits", "close", "closes", "liquidate", "flat",
})


def _polarity(text: str) -> frozenset[str]:
    return frozenset(re.findall(r"[a-z]+", text.lower())) & _POLARITY_WORDS


def _jaccard(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def _is_duplicate(rule: dict, kept: dict) -> bool:
    f1, f2 = _norm_formula(rule.get("formula")), _norm_formula(kept.get("formula"))
    if f1 and f2:
        # "σ_{t-1}" and "σt-1" are the same formula written two ways
        f1, f2 = (re.sub(r"[_^]", "", f) for f in (f1, f2))
        return len(f1) >= _MIN_FORMULA_CHARS and f1 == f2
    if f1 or f2:
        return False
    d1, d2 = _as_text(rule.get("description")), _as_text(kept.get("description"))
    if _polarity(d1) != _polarity(d2):
        return False   # "held when above X" and "otherwise held in cash" share words, not meaning
    return _jaccard(_words(d1), _words(d2)) >= TEXT_DUPLICATE_JACCARD


def dedupe_pillars(all_pillars: dict) -> list[str]:
    """
    Remove rules that repeat a rule already held by a canonical pillar.

    Mutates all_pillars. Returns one audit line per removed rule. A pillar left
    with no rules is marked absent with a note pointing at the canonical pillars.
    """
    ordered = sorted(
        (p for p in all_pillars if isinstance(all_pillars[p], dict)),
        key=lambda p: CANONICAL_ORDER.index(p) if p in CANONICAL_ORDER else len(CANONICAL_ORDER),
    )
    kept: list[tuple[str, dict]] = []
    removed: list[str] = []
    pointers: dict[str, set[str]] = {}

    for pillar in ordered:
        data = all_pillars[pillar]
        survivors = []
        for rule in data.get("rules", []) or []:
            twin = next(
                ((kp, kr) for kp, kr in kept if kp != pillar and _is_duplicate(rule, kr)),
                None,
            )
            if twin is None:
                survivors.append(rule)
                kept.append((pillar, rule))
                continue
            removed.append(
                f"{pillar}/{rule.get('rule_id')} duplicates {twin[0]}/{twin[1].get('rule_id')}"
            )
            pointers.setdefault(pillar, set()).add(twin[0])
        had_rules = bool(data.get("rules"))
        data["rules"] = survivors
        if had_rules and not survivors:
            data["present"] = False
            where = ", ".join(sorted(pointers.get(pillar, [])))
            data["missing_note"] = (
                f"No rules distinct from {where}; the paper's rules for this "
                "component are recorded there."
            )
    if removed:
        logger.info("Dedupe removed %d duplicate rule(s)", len(removed))
    return removed


# ---------------------------------------------------------------------------
# 1b. Rules the model put in risk_management that belong elsewhere
# ---------------------------------------------------------------------------

# Placement policy: stops and exit triggers -> exit, leverage/exposure caps ->
# position_sizing, cash allocation -> portfolio, cost assumptions -> backtesting.
# risk_management keeps only independent risk limits (per-trade risk, drawdown,
# concentration, hedges).
_STOP_WORDS = re.compile(
    r"stop[- ]?loss|trailing stop|stopped out|lower band|close[sd]? out|exit"
    r"|\bclos(?:e|es|ed|ing)\s+(?:it\b|(?:(?:the|a|an|all)\s+)?(?:existing\s+|open\s+)?positions?\b)", re.I)
_CASH_WORDS = re.compile(r"treasury|t-bill|uninvested cash|available cash|idle cash", re.I)
_COST_WORDS = re.compile(r"borrowing cost|financing cost|interest rate on", re.I)
_LEVERAGE_WORDS = re.compile(r"leverage|exposure cap|cap(?:s|ped)? (?:total )?(?:portfolio )?exposure", re.I)


def relocate_risk_rules(all_pillars: dict) -> list[str]:
    """
    Move or drop risk_management rules that the placement policy assigns to
    another pillar. A stop-type rule is dropped (not moved) when the exit
    pillar already holds a stop-type rule, since it restates it; if exit has
    none, it moves to exit. Mutates all_pillars; returns audit lines.
    """
    risk = all_pillars.get("risk_management")
    if not isinstance(risk, dict) or not risk.get("rules"):
        return []
    exit_data = all_pillars.setdefault("exit", {"present": False, "rules": []})
    exit_has_stop = any(
        _STOP_WORDS.search(_as_text(r.get("description"))) for r in exit_data.get("rules", []) or [])

    kept: list[dict] = []
    audit: list[str] = []
    for rule in risk["rules"]:
        text = _as_text(rule.get("description"))
        rid = rule.get("rule_id")
        if is_entry_stop(text):
            kept.append(rule)          # a stop from the buy point is real risk management
            continue
        if _COST_WORDS.search(text):
            target = "backtesting"
        elif _CASH_WORDS.search(text):
            target = "portfolio"
        elif _STOP_WORDS.search(text):
            if exit_has_stop:
                audit.append(f"risk_management/{rid} dropped: restates a stop rule in exit")
                continue
            target = "exit"
        elif _LEVERAGE_WORDS.search(text):
            target = "position_sizing"
        else:
            kept.append(rule)
            continue
        dest = all_pillars.setdefault(target, {"present": False, "rules": []})
        dest.setdefault("rules", []).append(rule)
        if dest.get("present") is False:
            dest["present"] = True
            dest.pop("missing_note", None)
        audit.append(f"risk_management/{rid} moved to {target}")

    risk["rules"] = kept
    if not kept:
        risk["present"] = False
        risk["missing_note"] = (
            "The paper specifies no risk limits beyond its stop and sizing rules, "
            "which are recorded under exit and position_sizing.")
    return audit


# ---------------------------------------------------------------------------
# 1c. Analysis the model filed as strategy
# ---------------------------------------------------------------------------

_REGRESSION = (
    re.compile(r"ε|\\(?:var)?epsilon"),
    re.compile(r"α|\\alpha"),
    re.compile(r"β|\\beta"),
)
_ANALYSIS_TITLE = re.compile(r"regress|decompos|right[- ]hand[- ]side", re.I)
_VOL_ESTIMATOR = re.compile(
    r"cent(?:er|re) of (?:the )?mass|ex[- ]ante[^.]{0,40}(?:variance|volatility)"
    r"|volatility (?:model|estimat)", re.I)


def _is_regression(rule: dict) -> bool:
    formula = _as_text(rule.get("formula"))
    return all(p.search(formula) for p in _REGRESSION)


def relocate_analysis_rules(all_pillars: dict, modifications: list[dict]) -> list[str]:
    """
    - A regression formula tests the paper's claim; it is not a trading rule.
      It moves to backtesting.
    - The volatility estimator that position sizing depends on belongs to
      position_sizing, not backtesting.
    - A "modification" that is a regression or decomposition changes nothing
      in the strategy and is removed (its title is kept in the audit).
    Mutates; returns audit lines.
    """
    audit: list[str] = []

    def move(rule: dict, source: str, target: str) -> None:
        all_pillars[source]["rules"].remove(rule)
        if not all_pillars[source]["rules"]:
            all_pillars[source]["present"] = False
        dest = all_pillars.setdefault(target, {"present": False, "rules": []})
        dest.setdefault("rules", []).append(rule)
        if dest.get("present") is False:
            dest["present"] = True
            dest.pop("missing_note", None)
        audit.append(f"{source}/{rule.get('rule_id')} moved to {target}")

    for pillar, data in list(all_pillars.items()):
        if pillar == "backtesting" or not isinstance(data, dict):
            continue
        for rule in [r for r in data.get("rules", []) or [] if _is_regression(r)]:
            move(rule, pillar, "backtesting")

    sizing = all_pillars.get("position_sizing")
    uses_volatility = isinstance(sizing, dict) and any(
        re.search(r"σ|\\sigma|vol", _as_text(r.get("formula")) + _as_text(r.get("description")), re.I)
        for r in sizing.get("rules", []) or [])
    backtesting = all_pillars.get("backtesting")
    if uses_volatility and isinstance(backtesting, dict):
        for rule in [
            r for r in backtesting.get("rules", []) or []
            if not _is_regression(r) and _VOL_ESTIMATOR.search(_as_text(r.get("description")))
        ]:
            move(rule, "backtesting", "position_sizing")

    for mod in list(modifications):
        if isinstance(mod, dict) and _ANALYSIS_TITLE.search(_as_text(mod.get("title"))):
            modifications.remove(mod)
            audit.append(f"modification removed as analysis: {mod.get('title')}")
    return audit


# ---------------------------------------------------------------------------
# 2. Unique rule ids
# ---------------------------------------------------------------------------

def uniquify_rule_ids(all_pillars: dict) -> list[str]:
    """
    Prefix a rule id with its pillar name when an earlier pillar already uses it
    (e.g. backtesting "universe_1" -> "backtesting.universe_1"). Returns the
    renames as "old -> new" audit lines.
    """
    seen: set[str] = set()
    renames: list[str] = []
    for pillar, data in all_pillars.items():
        if not isinstance(data, dict):
            continue
        for rule in data.get("rules", []) or []:
            rid = str(rule.get("rule_id", ""))
            if rid in seen:
                new = f"{pillar}.{rid}"
                renames.append(f"{pillar}/{rid} -> {new}")
                rule["rule_id"] = new
                rid = new
            seen.add(rid)
    return renames


# ---------------------------------------------------------------------------
# 3. Information the paper does not state
# ---------------------------------------------------------------------------

# Pillars whose missing parameters stop a strategy being implementable as-is.
CORE_PILLARS = ("entry_signal", "exit", "position_sizing", "risk_management")

# Standalone lowercase letters in a formula that are indices, not parameters.
_INDEX_LETTERS = frozenset("ijtex")
_LOWER_SYMBOL = re.compile(r"(?<![A-Za-z])[a-z](?![A-Za-z])")

_ASSIGN = re.compile(r"(?<![<>!=])=(?!=)")
_COST_TERMS = re.compile(
    r"transaction costs?|trading costs?|commissions?|slippage|bid[- ]ask", re.I)
_COST_RATE = re.compile(
    r"\$\s?\d+(?:\.\d+)?\s*(?:per|/|a)\s*(?:share|contract|trade|lot)|"
    r"\d+(?:\.\d+)?\s*(?:bps|basis points)|costs?\s+(?:of|at)\s+\d", re.I)
_TABLE_REF = re.compile(r"\bTable\s+(\d+)")


def _symbol_has_value(symbol: str, text: str) -> bool:
    links = r"=|≥|≤|equals|set to"
    if len(symbol) > 1 and symbol.isupper():
        links += r"|of(?:\s+approximately)?"      # "a VM of 1"
    return bool(re.search(
        rf"(?<![A-Za-z]){re.escape(symbol)}\s*(?:{links})\s*\d", text))


def _formula_symbols(rule: dict) -> set[str]:
    formula = _as_text(rule.get("formula"))
    return {s for s in _LOWER_SYMBOL.findall(formula) if s not in _INDEX_LETTERS}


def _assigned_symbols(all_pillars: dict) -> set[str]:
    """Single letters that a formula defines (its left-hand side), e.g. the weight w."""
    out: set[str] = set()
    for data in all_pillars.values():
        if not isinstance(data, dict):
            continue
        for rule in data.get("rules", []) or []:
            parts = _ASSIGN.split(_as_text(rule.get("formula")), maxsplit=1)
            if len(parts) == 2:
                out.update(_LOWER_SYMBOL.findall(parts[0]))
    return out


def find_missing_information(all_pillars: dict, source_text: str) -> dict[str, list[str]]:
    """
    Record what the paper leaves unstated, by pillar.

    - Formula parameters (single letters like n, k, and names the guard finds
      undefined like TargetVol) with no stated value in the paper text.
    - Transaction costs / slippage: absent, or mentioned without a rate.
    - Result tables the paper refers to whose values are not in any rule.

    Returns {pillar: [message, ...]}; empty when nothing is missing.
    """
    findings: dict[str, list[str]] = {}

    def add(pillar: str, msg: str) -> None:
        findings.setdefault(pillar, []).append(msg)

    undefined_by_pillar: dict[str, set[str]] = {}
    for flag in check_undefined_variables(all_pillars):
        undefined_by_pillar.setdefault(flag.pillar, set()).update(flag.undefined_variables)

    assigned = _assigned_symbols(all_pillars)
    for pillar, data in all_pillars.items():
        if not isinstance(data, dict):
            continue
        letters: set[str] = set()
        for rule in data.get("rules", []) or []:
            letters |= _formula_symbols(rule)
        letters -= assigned
        unvalued = sorted(s for s in letters if not _symbol_has_value(s, source_text))
        names = sorted(
            s for s in undefined_by_pillar.get(pillar, set())
            if not _symbol_has_value(s, source_text)
        )
        if unvalued:
            add(pillar, f"Parameter value not stated in the paper: {', '.join(unvalued)}.")
        if names:
            add(pillar, "Symbol used in a formula with no definition or value in the "
                        f"paper: {', '.join(names)}.")

    backtesting = all_pillars.get("backtesting")
    if isinstance(backtesting, dict) and (backtesting.get("rules") or backtesting.get("present")):
        match = _COST_TERMS.search(source_text)
        if not match:
            add("backtesting", "Transaction costs and slippage are not mentioned in the paper.")
        else:
            window = source_text[max(0, match.start() - 150): match.end() + 150]
            if not _COST_RATE.search(window) and not _COST_RATE.search(source_text):
                add("backtesting",
                    "Transaction costs are mentioned in the paper but no cost rate is stated.")

        tables = sorted({int(n) for n in _TABLE_REF.findall(source_text)})
        if tables:
            add("backtesting",
                "Result tables referenced in the paper (Table "
                + ", ".join(map(str, tables))
                + ") may not be fully captured in reported_results; the PDF text does "
                "not preserve column alignment.")
    return findings


def apply_missing_information(all_pillars: dict, findings: dict[str, list[str]]) -> None:
    """
    Write findings into each pillar's missing_note and mark a pillar that has
    rules as "partial" (described, but incomplete). Absent pillars stay absent.
    """
    for pillar, messages in findings.items():
        data = all_pillars.get(pillar)
        if not isinstance(data, dict) or not messages:
            continue
        note = " ".join(messages)
        existing = _as_text(data.get("missing_note")).strip()
        if note not in existing:
            data["missing_note"] = f"{existing} {note}".strip()
        if data.get("present") is True and data.get("rules"):
            data["present"] = "partial"


def core_missing_summary(findings: dict[str, list[str]]) -> list[str]:
    """Short labels for core-pillar gaps, e.g. 'entry_signal: n, k'."""
    out = []
    for pillar in CORE_PILLARS:
        for msg in findings.get(pillar, []):
            if "Parameter value" in msg or "Symbol used" in msg:
                detail = msg.split(":", 1)[1].strip().rstrip(".")
                out.append(f"{pillar}: {detail}")
    return out


# ---------------------------------------------------------------------------
# 4. Source reference correction
# ---------------------------------------------------------------------------

_SECTION_NO = re.compile(r"^(\d+(?:\.\d+)*)\s")
_REF_SECTION = re.compile(r"(Section\s+)(\d+(?:\.\d+)*)", re.I)
_REF_PAGE = re.compile(r"p\.?\s*(\d+)(?:\s*[-–]\s*(\d+))?", re.I)
_PAGE_LINE = re.compile(r"^\[page (\d+)\]$")

MAX_CITED_SCORE = 0.3       # only move a citation when the cited section barely contains the rule
MIN_SECTION_SCORE = 0.5     # a better section must cover at least this share of the rule's words
MIN_SECTION_GAIN = 0.15     # and beat the cited section by this much
MIN_LINE_SCORE = 0.5        # best line must cover this share for a page correction


class _Segment:
    def __init__(self, number: str, content: str) -> None:
        self.number = number
        self.words = _words(content)
        self.lines: list[tuple[int, set[str]]] = []
        self.pages: list[int] = []
        page = 1
        for line in content.splitlines():
            m = _PAGE_LINE.match(line.strip())
            if m:
                page = int(m.group(1))
                continue
            self.lines.append((page, _words(line)))
            self.pages.append(page)


def _segments(sections: Iterable[Any]) -> dict[str, _Segment]:
    out: dict[str, _Segment] = {}
    for s in sections:
        m = _SECTION_NO.match(s.heading)
        if m:
            out[m.group(1)] = _Segment(m.group(1), s.content)
    return out


def _coverage(words: set[str], other: set[str]) -> float:
    return len(words & other) / len(words) if words else 0.0


def fix_source_refs(rules: Iterable[dict], sections: Iterable[Any]) -> list[str]:
    """
    Correct a rule's "Section X, p.N" citation, conservatively: the section is
    moved only when the cited section barely contains the rule's words and
    another section clearly does; the page is corrected only when it falls
    outside the section's pages or the section changed. Model citations are
    usually right, so a doubtful correction is left alone. Pass whole sections
    (size-guard parts lose their page markers). Everything else in the ref is kept.

    Mutates the rules. Returns audit lines "rule_id: old -> new".
    """
    segments = _segments(sections)
    if not segments:
        return []
    changes: list[str] = []
    for rule in rules:
        ref = rule.get("source_ref")
        if not isinstance(ref, str):
            continue
        m = _REF_SECTION.search(ref)
        if not m:
            continue
        words = _words(" ".join(
            _as_text(rule.get(k)) for k in ("description", "formula", "evidence")))
        if not words:
            continue
        cited = m.group(2)
        scores = {n: _coverage(words, seg.words) for n, seg in segments.items()}
        best = max(scores, key=scores.get)
        target = cited
        if (
            best != cited
            and scores.get(cited, 0.0) < MAX_CITED_SCORE
            and scores[best] >= MIN_SECTION_SCORE
            and scores[best] >= scores.get(cited, 0.0) + MIN_SECTION_GAIN
        ):
            target = best
        new_ref = ref
        if target != cited:
            new_ref = _REF_SECTION.sub(lambda mm: f"{mm.group(1)}{target}", new_ref, count=1)
        seg = segments.get(target)
        if seg:
            scored = [(_coverage(words, lw), page) for page, lw in seg.lines]
            if scored:
                line_score, page = max(scored)
                pm = _REF_PAGE.search(new_ref)
                if pm and line_score >= MIN_LINE_SCORE:
                    lo = int(pm.group(1))
                    hi = int(pm.group(2) or lo)
                    # A page the section does not even span is wrong. Inside the
                    # section's span it is left alone, unless the section changed.
                    outside = not (min(seg.pages) <= lo and hi <= max(seg.pages))
                    if (target != cited or outside) and not lo <= page <= hi:
                        new_ref = _REF_PAGE.sub(f"p.{page}", new_ref, count=1)
        if new_ref != ref:
            rule["source_ref"] = new_ref
            changes.append(f"{rule.get('rule_id')}: {ref} -> {new_ref}")
    return changes


# ---------------------------------------------------------------------------
# 5. Equation coverage
# ---------------------------------------------------------------------------

_EQ_NUMBER = re.compile(r"^\((\d{1,3})\)$")
_MAX_EQ_LINES = 8
_PROSE_WORD = re.compile(r"\b[a-z]{3,}\b")   # equations are mostly symbols and CamelCase names
_PROSE_MIN_WORDS = 4
_PROSE_MIN_LEN = 4        # lowercase words this long are prose, not symbols
_RELATION = re.compile(r"=|≥|≤|<|>")
_MIN_EQ_TOKEN_LEN = 3
EQUATION_COVERED_SHARE = 0.5   # share of an equation's tokens a rule's formula must contain
_EQ_STOP = frozenset({"max", "min", "sum", "and", "the", "for", "where", "with"})


def _eq_tokens(text: str) -> set[str]:
    """Symbol-like words: drops short words and lowercase prose words ("defines", "equal")."""
    return {
        t for t in re.findall(r"[A-Za-z]+", text)
        if len(t) >= _MIN_EQ_TOKEN_LEN
        and t.lower() not in _EQ_STOP
        and not (t.islower() and len(t) >= _PROSE_MIN_LEN)
    }


def find_numbered_equations(text: str) -> dict[int, str]:
    """
    Equations the paper numbers, e.g. "(3)" on its own line, mapped to the
    flattened equation text that precedes the number. Prose lines are skipped.
    """
    lines = [ln.strip() for ln in text.splitlines()]
    found: dict[int, str] = {}
    for i, line in enumerate(lines):
        m = _EQ_NUMBER.match(line)
        if not m:
            continue
        body: list[str] = []
        for prev in reversed(lines[max(0, i - _MAX_EQ_LINES): i]):
            if not prev or _EQ_NUMBER.match(prev) or _PAGE_LINE.match(prev):
                break
            if len(_PROSE_WORD.findall(prev)) >= _PROSE_MIN_WORDS:
                break  # a prose line, not part of the equation
            body.append(prev)
        eq = " ".join(reversed(body))
        if _RELATION.search(eq) and _eq_tokens(eq):
            found.setdefault(int(m.group(1)), eq)
    return found


def equations_not_captured(source_text: str, rules: Iterable[dict]) -> list[str]:
    """
    Numbered equations in the paper that no extracted rule's formula covers.

    The model sometimes skips equations from one run to the next. This is the
    free check that makes such a miss visible instead of silent. Returns
    "Eq N: <equation text>" lines.
    """
    formula_tokens = [_eq_tokens(_as_text(r.get("formula"))) for r in rules if isinstance(r, dict)]
    missed: list[str] = []
    for number, eq in sorted(find_numbered_equations(source_text).items()):
        tokens = _eq_tokens(eq)
        best = max((len(tokens & ft) / len(tokens) for ft in formula_tokens), default=0.0)
        if best < EQUATION_COVERED_SHARE:
            missed.append(f"Eq {number}: {eq[:80]}")
    return missed


def missed_equations_by_section(
    sections: dict[int, Any], rules: Iterable[dict]
) -> dict[int, list[str]]:
    """
    Per section index, the numbered equations in that section's text that no
    rule's formula covers. Used to target a retry at the right section.
    """
    rules = list(rules)
    return {
        idx: missed
        for idx, section in sections.items()
        if (missed := equations_not_captured(section.content, rules))
    }


_EXTENSION_HEADING = re.compile(r"^(?:[\dIVXA-Z]{1,4}(?:\.\d+)*\.?\s+)?(?:extensions?|robustness)\b", re.I)
_SECTION_REF = re.compile(r"\bsection\s+(\d+)\b", re.I)
_EXTENSION_OVERLAP = 0.65


def drop_extension_copies(pillars: dict, modifications: list, sections: list) -> list[str]:
    """
    Remove base-pillar rules that repeat a modification and cite a section the
    paper itself heads "Extension" or "Robustness". Both conditions are needed:
    the model's modification list alone has included base rules before.
    Mutates pillars; returns "rule_id (repeats mod rule)" for the audit.
    """
    extension = {
        s.index for s in sections if _EXTENSION_HEADING.match(s.heading.strip())
    }
    variants = [
        (str(r.get("rule_id")), _content_words(r.get("description")))
        for m in modifications if isinstance(m, dict)
        for r in m.get("rules", []) or [] if isinstance(r, dict)
    ]
    removed: list[str] = []
    for data in pillars.values():
        if not isinstance(data, dict) or not data.get("rules"):
            continue
        kept = []
        for rule in data["rules"]:
            ref = _SECTION_REF.search(str(rule.get("source_ref") or ""))
            words = _content_words(rule.get("description"))
            twin = None
            if ref and int(ref.group(1)) in extension and words:
                twin = next(
                    (rid for rid, other in variants if other
                     and len(words & other) / min(len(words), len(other)) >= _EXTENSION_OVERLAP),
                    None,
                )
            if twin:
                removed.append(f"{rule.get('rule_id')} (repeats {twin})")
            else:
                kept.append(rule)
        data["rules"] = kept
    return removed


def _content_words(text: object) -> set[str]:
    return set(re.findall(r"[a-z0-9]{2,}", str(text or "").lower())) - _FILLER_WORDS


_FILLER_WORDS = {"the", "of", "in", "to", "and", "or", "if", "on", "as", "with", "are", "is", "all"}


# ---------------------------------------------------------------------------
# 6. Two versions of the strategy in the base rules
# ---------------------------------------------------------------------------

# Papers often build a strategy in stages. The base rules must hold one of them.
_TRADING_PILLARS = ("entry_signal", "exit", "position_sizing", "risk_management", "portfolio")
_EARLIER_VERSION = re.compile(
    r"\bbase[- ](?:model|version|variant|portfolio)\b|\bvariants?\b|\b(?:initial|original) (?:model|version)\b",
    re.I)
_MAX_LHS_CHARS = 60


def find_competing_definitions(all_pillars: dict) -> list[str]:
    """
    Signs that the base rules mix alternative versions: one quantity defined by
    different formulas, or a trading rule that names itself a variant or the
    base model. A reviewer decides which version is the strategy; nothing is
    removed here.
    """
    definitions: dict[str, dict[str, list[str]]] = {}
    shown: dict[str, str] = {}
    findings: list[str] = []
    for pillar in _TRADING_PILLARS:
        data = all_pillars.get(pillar)
        if not isinstance(data, dict):
            continue
        for rule in data.get("rules", []) or []:
            rid = str(rule.get("rule_id"))
            if _EARLIER_VERSION.search(_as_text(rule.get("description"))):
                findings.append(f"{rid} names a version of the strategy: "
                                f"{_as_text(rule.get('description'))[:120]}")
            for line in _as_text(rule.get("formula")).splitlines():
                parts = _ASSIGN.split(line, maxsplit=1)
                if len(parts) != 2:
                    continue
                name, value = (re.sub(r"[_^]", "", _norm_formula(p)) for p in parts)
                if not value or len(name) > _MAX_LHS_CHARS or not re.search(r"[^\W\d_]", name):
                    continue
                shown.setdefault(name, parts[0].strip())
                rules = definitions.setdefault(name, {}).setdefault(value, [])
                if rid not in rules:
                    rules.append(rid)
    for name, values in definitions.items():
        if len(values) > 1:
            who = " | ".join(", ".join(ids) for ids in values.values())
            findings.append(f"{shown[name]} is defined {len(values)} different ways: {who}")
    return findings


# ---------------------------------------------------------------------------
# 7. Result figures the paper has that were not captured
# ---------------------------------------------------------------------------

_RESULT_FIGURES = {
    "maximum drawdown": (re.compile(r"\bMDD\b|max(?:imum|\.)? draw[- ]?down", re.I), re.compile(r"draw|mdd", re.I)),
    "Sharpe ratio": (re.compile(r"sharpe", re.I), re.compile(r"sharpe", re.I)),
}


def result_figures_not_captured(source_text: str, results: Iterable[Any]) -> list[str]:
    """Headline measures the paper mentions of which no reported result was captured."""
    captured = " ".join(_as_text(r.get("metric")) for r in results or [] if isinstance(r, dict))
    return [
        f"The paper mentions {label}, but no such result was captured."
        for label, (mentioned, metric) in _RESULT_FIGURES.items()
        if mentioned.search(source_text) and not metric.search(captured)
    ]

