# src/quantforge/strategy/extraction/pdf_checks.py
"""
Checks on the PDF layout that plain text extraction destroys (zero LLM cost).

- A number set as separate glyphs ("6" "0") reaches the text as two numbers,
  and the model reads "6 days" where the page prints 60.
- Two-dimensional equations lose their subscripts and fractions, and broken
  fonts turn them into unrelated characters. Formulas cited from such pages
  cannot be trusted without looking at the page.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable
from pathlib import Path

logger = logging.getLogger(__name__)

# Two digit words on one line closer than this share of the text height are one number.
_MAX_DIGIT_GAP = 0.25

_PAGE_MARKER = re.compile(r"^--- Page (\d+) ---$", re.M)
_EQ_NUMBER_LINE = re.compile(r"^\s*(?:\S{0,3}\s+)?\(\d{1,2}\)\s*$", re.M)
# Scripts that an English paper only contains when a math font maps to the wrong code points.
_BROKEN_GLYPHS = re.compile(r"[܀-෿]")
_REF_PAGES = re.compile(r"\bpp?\.?\s*(\d+)(?:\s*[-–]\s*(\d+))?", re.I)


def find_split_numbers(pdf_path: Path) -> dict[int, list[str]]:
    """Numbers the page prints as one but the text layer holds as separate digits."""
    import fitz

    found: dict[int, list[str]] = {}
    with fitz.open(pdf_path) as doc:
        for page_no, page in enumerate(doc, start=1):
            words = [w for w in page.get_text("words") if re.fullmatch(r"\d", w[4])]
            words.sort(key=lambda w: (round(w[1]), w[0]))
            run: list[tuple] = []
            for w in [*words, None]:
                if run and w is not None:
                    prev = run[-1]
                    height = prev[3] - prev[1]
                    if (
                        abs(w[1] - prev[1]) < 1
                        and abs((w[3] - w[1]) - height) < 1
                        and 0 <= w[0] - prev[2] < _MAX_DIGIT_GAP * height
                    ):
                        run.append(w)
                        continue
                if len(run) > 1:
                    found.setdefault(page_no, []).append("".join(r[4] for r in run))
                run = [w] if w is not None else []
    return found


def annotate_split_numbers(sections: list[dict], split: dict[int, list[str]]) -> list[dict]:
    """
    Tell the model, in every section that covers the page, which numbers may
    appear broken apart. A page is shared by several sections, so a note at the
    page break alone would miss most of them. Returns new dicts.
    """
    out = []
    for section in sections:
        content = section.get("content", "")
        notes = [
            f"(Layout note: page {page} prints these numbers, which may appear in the text "
            f"with their digits separated: {', '.join(dict.fromkeys(numbers))}.)"
            for page, numbers in sorted(split.items()) if f"[page {page}]" in content
        ]
        out.append({**section, "content": "\n".join([content, *notes])} if notes else section)
    return out


def unreliable_equation_pages(text: str) -> set[int]:
    """Pages holding a numbered display equation or characters from a broken math font."""
    parts = _PAGE_MARKER.split(text)
    return {
        int(parts[i]) for i in range(1, len(parts) - 1, 2)
        if _EQ_NUMBER_LINE.search(parts[i + 1]) or _BROKEN_GLYPHS.search(parts[i + 1])
    }


def display_equation_pages(pdf_path: Path) -> set[int]:
    """
    Pages with display equations the text alone does not reveal, such as
    unnumbered ones: a large math operator is set on the page, or an equation
    can be rebuilt from its character positions.
    """
    import fitz

    from quantforge.strategy.extraction.layout_equations import page_equations

    pages: set[int] = set()
    with fitz.open(pdf_path) as doc:
        for page_no, page in enumerate(doc, start=1):
            spans = (
                span
                for block in page.get_text("dict")["blocks"]
                for line in block.get("lines", [])
                for span in line["spans"]
            )
            # CMEX is TeX's font for large operators and tall brackets
            if (
                any("CMEX" in s["font"] or any(c in s["text"] for c in "∑∏∫") for s in spans)
                or page_equations(page)[0]
            ):
                pages.add(page_no)
    return pages


def _cited_pages(rule: dict) -> set[int]:
    cited: set[int] = set()
    for m in _REF_PAGES.finditer(str(rule.get("source_ref", ""))):
        lo = int(m.group(1))
        cited.update(range(lo, int(m.group(2) or lo) + 1))
    return cited


def equation_pages_without_formula(rules: Iterable[dict], pages: set[int]) -> list[int]:
    """Equation pages no extracted formula cites: an equation there may be missing."""
    covered: set[int] = set()
    for rule in rules:
        if rule.get("formula"):
            covered |= _cited_pages(rule)
    return sorted(pages - covered)


def formulas_to_verify(rules: Iterable[dict], pages: set[int]) -> list[str]:
    """Rules with a formula cited from an unreliable page: "rule_id (p.N)"."""
    out = []
    for rule in rules:
        if not rule.get("formula"):
            continue
        hit = sorted(_cited_pages(rule) & pages)
        if hit:
            out.append(f"{rule.get('rule_id')} (p.{', '.join(map(str, hit))})")
    return out


_CAPTION = re.compile(r"^\s*((?:Figure|Table|Exhibit)\s+\d+[a-z]?\b\s*[:.\u2013\u2014-][^\n]*)", re.M)
_MIN_PICTURE_SHARE = 0.03     # smaller images are logos and rules
_MAX_PICTURE_PAGE_CHARS = 250  # a following page this empty only holds the picture


def pictured_figures(pdf_path: Path) -> list[dict]:
    """
    Captioned figures and tables that are pictures, so their numbers are not in
    the text. A caption counts when its page, or a nearly empty next page, holds
    a sizeable image. Returns [{"page": n, "caption": text}].
    """
    try:
        import fitz

        with fitz.open(pdf_path) as doc:
            pages = [(page.get_text(), _has_picture(page)) for page in doc]
    except Exception as e:  # a failed check must not stop extraction
        logger.warning("Picture check failed for %s: %s", pdf_path, e)
        return []

    found: list[dict] = []
    for n, (text, picture) in enumerate(pages):
        after = pages[n + 1] if n + 1 < len(pages) else ("", False)
        if not picture and not (after[1] and len(after[0].strip()) <= _MAX_PICTURE_PAGE_CHARS):
            continue
        found += [{"page": n + 1, "caption": " ".join(m.split())[:120]}
                  for m in _CAPTION.findall(text)]
    return found


def _has_picture(page) -> bool:
    area = abs(page.rect.width * page.rect.height)
    for info in page.get_image_info():
        x0, y0, x1, y1 = info["bbox"]
        if area and (x1 - x0) * (y1 - y0) / area >= _MIN_PICTURE_SHARE:
            return True
    return False
