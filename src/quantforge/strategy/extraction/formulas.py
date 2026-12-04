# src/quantforge/strategy/extraction/formulas.py
"""
Formula transcription from page images.

Plain text extraction destroys two-dimensional equations (subscripts, fractions,
sums) and broken math fonts turn them into unrelated characters, so no prompt
over that text can recover them. The pages that hold equations are rendered and
read by a vision-capable model with a formula-only prompt. The transcriptions are
added to the sections they belong to before pillar extraction.

A transcription is a model's reading, not proof: formulas still need a human
check against the page before a spec is approved.
"""

from __future__ import annotations

import json
import logging
from collections import Counter
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from quantforge.llm.budget import BudgetExhaustedError, BudgetManager
from quantforge.llm.prompts.strategy.formulas import (
    FORMULAS_SYSTEM_PROMPT,
    build_formulas_prompt,
)
from quantforge.llm.provider import LLMRequest
from quantforge.strategy.extraction.postprocess import _norm_formula
from quantforge.strategy.extraction.pdf_checks import _cited_pages

logger = logging.getLogger(__name__)

_PAGE_TAG = re.compile(r"\[page (\d+)\]")
_WORD = re.compile(r"[a-z]{3,}")
BLOCK_PREFIXES = {
    "layout": "[Formula rebuilt from the layout of page ",
    "image": "[Formula read from the image of page ",
}


@dataclass
class FormulaResult:
    formulas: list[dict] = field(default_factory=list)
    pages_read: list[int] = field(default_factory=list)
    pages_skipped: list[int] = field(default_factory=list)  # over the page cap or failed
    input_tokens: int = 0
    output_tokens: int = 0
    error: str | None = None


def render_pages(pdf_path: Path, pages: Iterable[int], dpi: int) -> list[bytes]:
    """PNG images of the given 1-based pages."""
    import fitz

    with fitz.open(pdf_path) as doc:
        return [doc[p - 1].get_pixmap(dpi=dpi).tobytes("png") for p in pages]


def _parse(content: str, allowed: set[int]) -> list[dict]:
    text = content.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-z]*\n?|\n?```$", "", text)
    items = json.loads(text, strict=False).get("formulas", [])
    if not isinstance(items, list):
        raise ValueError("'formulas' must be a list")
    return [
        f for f in items
        if isinstance(f, dict) and str(f.get("formula", "")).strip()
        and str(f.get("page", "")).isdigit() and int(f["page"]) in allowed
    ]


async def transcribe_formulas(
    pdf_path: Path,
    pages: Iterable[int],
    budget_manager: BudgetManager,
    *,
    model: str | None,
    max_pages: int,
    pages_per_call: int,
    dpi: int,
    max_tokens: int,
    paper_id: str | None = None,
) -> FormulaResult:
    """
    Read the formulas on `pages`. Failures are reported in the result and never
    stop the extraction. A page that fails or exceeds the cap is listed in
    `pages_skipped` so it is not mistaken for a page without formulas.
    """
    wanted = sorted(set(pages))
    result = FormulaResult(pages_skipped=wanted[max_pages:])
    batch_list = wanted[:max_pages]
    for start in range(0, len(batch_list), pages_per_call):
        batch = batch_list[start:start + pages_per_call]
        try:
            request = LLMRequest(
                prompt=build_formulas_prompt(batch),
                system_prompt=FORMULAS_SYSTEM_PROMPT,
                max_tokens=max_tokens,
                images=render_pages(pdf_path, batch, dpi),
                model=model,
            )
            response = await budget_manager.call(
                request=request, task="strategy_extraction_formulas", paper_id=paper_id)
            result.input_tokens += response.input_tokens
            result.output_tokens += response.output_tokens
            result.formulas.extend(_parse(response.content, set(batch)))
            result.pages_read.extend(batch)
        except BudgetExhaustedError as e:
            result.error = f"budget exhausted: {e}"
            result.pages_skipped = sorted(
                set(result.pages_skipped) | set(batch_list[start:]))
            break
        except Exception as e:  # reported, never silent
            logger.warning("Formula transcription failed for pages %s: %s", batch, e)
            result.error = str(e)
            result.pages_skipped = sorted(set(result.pages_skipped) | set(batch))
    return result


def _section_pages(content: str) -> set[int]:
    return {int(p) for p in _PAGE_TAG.findall(content)}


def _block(formula: dict) -> str:
    label = str(formula.get("label") or "").strip()
    prefix = BLOCK_PREFIXES[formula.get("source", "image")]
    head = f"{prefix}{formula['page']}" + (f", equation ({label})" if label else "")
    parts = [f"{head}] {str(formula['formula']).strip()}"]
    if formula.get("defines"):
        parts.append(f"Defines: {formula['defines']}")
    params = [
        f"{p.get('name')} = {p.get('value')}"
        for p in formula.get("parameters") or [] if isinstance(p, dict)
    ]
    if params:
        parts.append("Stated values: " + "; ".join(params))
    if formula.get("legible") is False:
        parts.append("Partly unreadable in the image.")
    return " | ".join(parts)


def attach_formulas(sections: list[dict], formulas: list[dict]) -> list[dict]:
    """
    Append each transcription to one section: among those spanning its page, the
    one whose prose best matches the transcription's context. Returns new dicts.
    """
    out = [dict(s) for s in sections]
    pages = [_section_pages(s.get("content", "")) for s in out]
    words = [set(_WORD.findall(s.get("content", "").lower())) for s in out]
    for formula in formulas:
        page = int(formula["page"])
        candidates = [i for i, p in enumerate(pages) if page in p]
        if not candidates:
            # sections without page tags (no re-segmentation): keep it as its own section
            out.append({"heading": f"Formulas on page {page}",
                        "content": f"[page {page}]\n{_block(formula)}"})
            pages.append({page})
            words.append(set())
            continue
        context = set(_WORD.findall(
            f"{formula.get('context', '')} {formula.get('defines', '')}".lower()))
        best = max(candidates, key=lambda i: len(context & words[i]))
        out[best]["content"] = f"{out[best]['content']}\n{_block(formula)}"
    return out


def check_against_page_readings(
    rules: Iterable[dict], formulas: list[dict],
) -> tuple[list[str], list[str]]:
    """
    `formulas` are page readings (layout rebuilds and image transcriptions).
    Returns (rule ids whose formula equals one, readings no rule carries).
    """
    rules = list(rules)
    legible = [f for f in formulas if f.get("legible") is not False]
    known = {_norm_formula(f["formula"]): f for f in legible}
    matched: list[str] = []
    used: set[str] = set()
    for rule in rules:
        key = _norm_formula(rule.get("formula"))
        if key and key in known:
            matched.append(str(rule.get("rule_id")))
            used.add(key)
    # A reading is also carried when it is part of a rule's formula (a rule may
    # hold two equations) or differs only in how subscripts are written. This
    # silences the warning; it does not count as a checked formula.
    held = [_loose(r.get("formula")) for r in rules if r.get("formula")]
    unused = [
        f"p.{f['page']}: {' '.join(str(f['formula']).split())[:160]}"
        for k, f in known.items()
        if k not in used and not any(_loose(f["formula"]) in h for h in held)
    ]
    return matched, unused


def _loose(formula: object) -> str:
    return re.sub(r"[_^]", "", _norm_formula(formula))


# Share of letters and digits two formulas must have in common to be the same one.
_SAME_FORMULA = 0.85
_CLEAR_LEAD = 0.03


def _symbols(formula: object) -> Counter:
    return Counter(c for c in str(formula).lower() if c.isalnum())


def _overlap(a: Counter, b: Counter) -> float:
    total = sum(a.values()) + sum(b.values())
    return 2 * sum((a & b).values()) / total if total else 0.0


def apply_page_readings(rules: Iterable[dict], formulas: list[dict]) -> list[str]:
    """
    Replace a formula the text layer scattered over several lines with the page
    reading of the same equation. The text layer keeps the characters but loses
    their order, so readings are matched on the letters and digits they share,
    on the cited page or its neighbour, and only when one reading clearly wins.
    The scattered text stays in the notes. Mutates; returns the rule ids.
    """
    changed: list[str] = []
    for rule in rules:
        formula = rule.get("formula")
        if not isinstance(formula, str) or "\n" not in formula:
            continue
        cited = _cited_pages(rule)
        near = {p + d for p in cited for d in (-1, 0, 1)}
        scored: dict[str, tuple[float, dict]] = {}
        for reading in formulas:
            if reading.get("legible") is False or reading.get("page") not in near:
                continue
            key = "".join(str(reading["formula"]).split())
            scored[key] = (_overlap(_symbols(formula), _symbols(reading["formula"])), reading)
        ranked = sorted(scored.values(), key=lambda s: s[0], reverse=True)
        if not ranked or ranked[0][0] < _SAME_FORMULA:
            continue
        if len(ranked) > 1 and ranked[0][0] - ranked[1][0] < _CLEAR_LEAD:
            continue
        best = ranked[0][1]
        note = f"Formula taken from the reading of page {best['page']}; text layer: {' '.join(formula.split())}"
        rule["notes"] = f"{rule.get('notes') or ''} {note}".strip()
        rule["formula"] = best["formula"]
        changed.append(str(rule.get("rule_id")))
    return changed
