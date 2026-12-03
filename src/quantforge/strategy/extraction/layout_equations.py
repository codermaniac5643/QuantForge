# src/quantforge/strategy/extraction/layout_equations.py
"""
Rebuild display equations from character positions (no model, zero cost).

The PDF text layer stores every character's position and size; plain text
extraction discards them and scatters an equation into fragments. Here
subscripts, superscripts, big-operator limits, fraction bars and overlines are
recovered from that geometry.

An equation is only offered when it passes the reliability checks. Pages with an
equation that cannot be rebuilt (broken math fonts, layouts not handled) are
reported so they can be read another way.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, replace
from pathlib import Path

# prose lines hold several lowercase words; variable names are mostly CamelCase
_PROSE_WORD = re.compile(r"(?<![A-Za-z])[a-z]{3,}(?![A-Za-z])")
_PROSE_MIN_WORDS = 4
_SENTENCE_WORD = re.compile(r"(?<![A-Za-z])(?:[a-z]{4,}|[Tt]he|and|for)(?![A-Za-z])")
_FUNCTION_NAMES = frozenset({"sign", "sqrt"})
_SCRIPTS = re.compile(r"[_^]\{[^{}]*\}")
_EMPTY_BRACKETS = re.compile(r"\(\s*\)|\[\s*\]")
# signs of scripts attached to the wrong symbol: two of a kind in a row, a limit
# cut off at its relation, or a script hanging on an operator
_MISPLACED_SCRIPT = re.compile(
    r"_\{[^{}]*\}_\{|\^\{[^{}]*\}\^\{|[<≤=>≥]\}|[=+−]\s*[_^]\{")
# TeX's extension font reports letters for its big symbols
_CMEX_SYMBOLS = {"P": "∑", "X": "∑", "Q": "∏", "Y": "∏", "R": "∫", "Z": "∫",
                 "(": "(", ")": ")", "\x10": "(", "\x11": ")", "\x00": "(", "\x01": ")",
                 "\x12": "(", "\x13": ")", "∑": "∑", "∏": "∏", "∫": "∫"}
_RELATION = set("=≤≥≈∝≡")
_BIG_OPERATORS = set("∑∏∫")
_NOT_SIZE_REFERENCE = _BIG_OPERATORS | set("()[]{}|")
_BROKEN = re.compile(r"[�܀-෿-]")
_EQ_LABEL = re.compile(r"\((\d{1,3})\)\s*$")
_CONTROL = {"\x10": "(", "\x11": ")"}

_SCRIPT_SIZE = 0.85        # smaller than this share of the body size is a sub/superscript
_CLUSTER_GAP = 8.0         # points between lines of one equation
_MAX_CLUSTER_HEIGHT = 110.0
_MAX_CHARS = 220
_MAX_DIGIT_SHARE = 0.45    # above this the block is a table, not an equation
_MIN_EQUATION_CHARS = 6    # shorter pieces are stray limits or inline symbols
_NEIGHBOUR_GAP = 14.0      # a rejected piece this close may be part of an equation
_MIN_COLUMN_LINES = 8      # prose lines in each half before a page counts as two columns


@dataclass(frozen=True)
class Char:
    x0: float
    x1: float
    y: float               # baseline
    size: float
    text: str


@dataclass(frozen=True)
class Bar:
    x0: float
    x1: float
    y: float


def _body_size(chars: list[Char]) -> float:
    sizes = [c.size for c in chars if c.text[0] not in _NOT_SIZE_REFERENCE and c.text[0].isalnum()]
    return max(sizes or [c.size for c in chars])


def _median(values: list[float]) -> float:
    ordered = sorted(values)
    return ordered[len(ordered) // 2]


def _beyond_another_bar(c: Char, bar: Bar, bars: list[Bar]) -> bool:
    """True when a different fraction bar separates the character from this one."""
    mid = (c.x0 + c.x1) / 2
    low, high = sorted((bar.y, c.y - 0.3 * c.size))
    return any(
        other is not bar and other.x0 - 1 <= mid <= other.x1 + 1 and low + 0.5 < other.y < high - 0.5
        for other in bars
    )


def _apply_bars(chars: list[Char], bars: list[Bar]) -> list[Char]:
    """Fraction bars become "(num)/(den)"; a short bar with text only below is an overline."""
    for bar in sorted(bars, key=lambda b: b.x1 - b.x0):
        if not chars:
            break
        body = _body_size(chars)
        inside = [
            c for c in chars
            if bar.x0 - 1 <= (c.x0 + c.x1) / 2 <= bar.x1 + 1 and not _beyond_another_bar(c, bar, bars)
        ]
        above = [c for c in inside if bar.y - 2.2 * body < c.y <= bar.y + 1]
        below = [c for c in inside if bar.y + 1 < c.y < bar.y + 2.2 * body]
        if above and below:
            fraction = f"({_row(above)})/({_row(below)})"
            used = set(map(id, above + below))
            chars = [c for c in chars if id(c) not in used]
            chars.append(Char(bar.x0, bar.x1, bar.y + 0.3 * body, body, fraction))
        elif below and bar.x1 - bar.x0 < 1.5 * body:
            marked = {id(c) for c in below if c.text.isalpha() and c.size >= _SCRIPT_SIZE * body}
            chars = [replace(c, text=c.text + "̄") if id(c) in marked else c for c in chars]
    return chars


def _row(chars: list[Char]) -> str:
    """One baseline of mathematics, with scripts and operator limits."""
    body = _body_size(chars)
    full = [c for c in chars if c.size >= _SCRIPT_SIZE * body and c.text not in _BIG_OPERATORS]
    base = _median([c.y for c in full or chars])

    limits: dict[int, tuple[list[Char], list[Char]]] = {}
    taken: set[int] = set()
    for op in (c for c in chars if c.text in _BIG_OPERATORS):
        near = [
            c for c in chars
            if c.size < _SCRIPT_SIZE * body and op.x0 - 4 <= (c.x0 + c.x1) / 2 <= op.x1 + 4
        ]
        middle = base - 0.3 * body
        limits[id(op)] = ([c for c in near if c.y > middle], [c for c in near if c.y <= middle])
        taken |= set(map(id, near))

    out: list[str] = []
    sub: list[Char] = []
    sup: list[Char] = []
    last_x1: float | None = None

    def flush() -> None:
        # a subscript and superscript on the same symbol overlap in x; keep each whole
        for marker, group in (("_", sub), ("^", sup)):
            if group:
                out.append(marker + "{" + "".join(c.text for c in sorted(group, key=lambda c: c.x0)) + "}")
                group.clear()

    for c in sorted((c for c in chars if id(c) not in taken), key=lambda c: c.x0):
        small = c.size < _SCRIPT_SIZE * body and abs(c.y - base) > 0.5
        if small:
            (sub if c.y > base else sup).append(c)
        else:
            flush()
            if last_x1 is not None and c.x0 - last_x1 > 0.25 * body:
                out.append(" ")
            out.append(c.text)
            if id(c) in limits:
                low, high = limits[id(c)]
                for marker, group in (("_", low), ("^", high)):
                    if group:
                        out.append(marker + "{" + "".join(
                            g.text for g in sorted(group, key=lambda g: g.x0)) + "}")
        last_x1 = c.x1
    flush()
    return "".join(out).strip()


def rebuild_equation(chars: list[Char], bars: list[Bar]) -> str | None:
    """The equation as one line, or None when it cannot be trusted."""
    if not chars or any(_BROKEN.search(c.text) for c in chars):
        return None
    collapsed = _apply_bars(list(chars), bars)
    body = _body_size(collapsed)
    full = sorted(
        c.y for c in collapsed
        if c.size >= _SCRIPT_SIZE * body and c.text not in _BIG_OPERATORS
        and c.text not in "()[]{}"
    )
    # two body-size baselines far apart: a layout this rebuild does not handle
    if full and full[-1] - full[0] > 0.9 * body:
        return None
    text = _row(collapsed)
    # the relation must belong to the equation, not only to an operator's limits
    if not _RELATION & set(_SCRIPTS.sub("", text)):
        return None
    if len(text.replace(" ", "")) < _MIN_EQUATION_CHARS or text.endswith(","):
        return None
    if text.count("(") != text.count(")") or any(ord(ch) < 32 for ch in text):
        return None
    if (text[0] in "=_^" or text[-1] in "=+−-/" or _EMPTY_BRACKETS.search(text)
            or _MISPLACED_SCRIPT.search(text)):
        return None
    return text


def _symbol(char: str, font: str) -> str:
    if "CMEX" in font:
        return _CMEX_SYMBOLS.get(char, "\ufffd")   # unknown big symbol: do not guess
    return _CONTROL.get(char, char)


def _is_sentence(chars: list[Char]) -> bool:
    """Mathematics set inside running text: not a display equation."""
    words = _SENTENCE_WORD.findall(_SCRIPTS.sub(" ", _row(chars)))
    return any(w.lower() not in _FUNCTION_NAMES for w in words)


def _equation_numbers(lines: list, margin: float) -> set[str]:
    """Numbers printed at the right margin: each one should end up on an equation."""
    right = [c for *_, chars in lines for c in chars if c.x0 > margin]
    rows: dict[int, list[Char]] = {}
    for c in right:
        rows.setdefault(round(c.y), []).append(c)
    found = set()
    for row in rows.values():
        m = _EQ_LABEL.search("".join(c.text for c in sorted(row, key=lambda c: c.x0)))
        if m:
            found.add(m.group(1))
    return found


def _page_lines(page) -> list[tuple[str, float, float, list[Char]]]:
    lines = []
    for block in page.get_text("rawdict")["blocks"]:
        for line in block.get("lines", []):
            chars = [
                Char(c["bbox"][0], c["bbox"][2], c["origin"][1], span["size"],
                     _symbol(c["c"], span["font"]))
                for span in line["spans"] for c in span["chars"]
                if c["c"].strip() or "CMEX" in span["font"]
            ]
            if not chars:
                continue
            text = "".join(c["c"] for span in line["spans"] for c in span["chars"])
            lines.append((text, line["bbox"][1], line["bbox"][3], chars))
    return sorted(lines, key=lambda item: item[1])


def _page_bars(page) -> list[Bar]:
    bars = []
    for drawing in page.get_drawings():
        r = drawing["rect"]
        if r.height < 1.5 and 3 < r.width < 300:
            bars.append(Bar(r.x0, r.x1, (r.y0 + r.y1) / 2))
    return bars


def _columns(lines: list, width: float) -> list[tuple[float, float, list]]:
    """(left, right, lines) per text column, so two columns are never mixed."""
    middle = width / 2
    prose = [
        (chars[0].x0, chars[-1].x1) for t, _, _, chars in lines
        if len(_PROSE_WORD.findall(t)) >= _PROSE_MIN_WORDS
    ]
    left = sum(x1 <= middle + 10 for _, x1 in prose)
    right = sum(x0 >= middle - 10 for x0, _ in prose)
    if left < _MIN_COLUMN_LINES or right < _MIN_COLUMN_LINES:
        return [(0.0, width, lines)]
    halves: tuple[list, list] = ([], [])
    for line in lines:
        halves[min(c.x0 for c in line[3]) >= middle - 10].append(line)
    return [(0.0, middle, halves[0]), (middle, width, halves[1])]


def _column_equations(lines: list, bars: list[Bar], left: float, right: float) -> tuple[list[dict], bool]:
    prose = [
        (t, top, bottom) for t, top, bottom, _ in lines
        if len(_PROSE_WORD.findall(t)) >= _PROSE_MIN_WORDS
    ]
    clusters: list[list] = []
    for text, top, bottom, chars in lines:
        if len(_PROSE_WORD.findall(text)) >= _PROSE_MIN_WORDS:
            continue
        previous = clusters[-1] if clusters else None
        if previous and top - previous[1] < _CLUSTER_GAP and not any(
            previous[0] < p_top < top for _, p_top, _ in prose
        ):
            previous[1] = max(previous[1], bottom)
            previous[2].extend(chars)
        else:
            clusters.append([top, bottom, list(chars)])

    margin = left + 0.72 * (right - left)
    accepted: list[tuple[float, float, dict]] = []
    rejected: list[tuple[float, float]] = []
    unreadable = False
    for top, bottom, chars in clusters:
        joined = "".join(c.text for c in sorted(chars, key=lambda c: c.x0))
        if not joined:
            continue
        digits = sum(ch.isdigit() for ch in joined) / len(joined)
        if bottom - top > _MAX_CLUSTER_HEIGHT or len(chars) > _MAX_CHARS or digits > _MAX_DIGIT_SHARE:
            continue
        # the equation number at the right margin is a label, not part of the equation
        label = None
        at_margin = sorted((c for c in chars if c.x0 > margin), key=lambda c: c.x0)
        m = _EQ_LABEL.search("".join(c.text for c in at_margin))
        if m:
            label = m.group(1)
            number = set(map(id, at_margin[-len(m.group(0).strip()):]))
            chars = [c for c in chars if id(c) not in number]
        mathematical = bool((_RELATION | _BIG_OPERATORS) & set(joined))
        if not chars or not mathematical:
            continue
        row = _row(chars)
        local = [b for b in bars if top - 3 <= b.y <= bottom + 3 and left <= b.x0 < right]
        if label is None and (_is_sentence(chars) or re.match(r"\s*\(\d+\.\d+\)", row)):
            # inline mathematics, or a footnote listing t-statistics. A fraction
            # among word-like names is a display equation: have the page read.
            if local and "=" in joined and _is_sentence(chars):
                unreadable = True
                rejected.append((top, bottom))
            continue
        formula = rebuild_equation(chars, local)
        if formula is None:
            unreadable = True
            rejected.append((top, bottom))
            continue
        before = [t for t, p_top, _ in prose if p_top < top]
        accepted.append((top, bottom, {
            "label": label, "formula": formula,
            "context": before[-1].strip() if before else "",
            "source": "layout",
        }))

    found = [
        equation for top, bottom, equation in accepted
        if not any(r_top - bottom < _NEIGHBOUR_GAP and top - r_bottom < _NEIGHBOUR_GAP
                   for r_top, r_bottom in rejected)
    ]
    expected = _equation_numbers(lines, margin)
    if len(found) < len(accepted) or expected - {f["label"] for f in found}:
        unreadable = True
    return found, unreadable


def page_equations(page) -> tuple[list[dict], bool]:
    """
    (rebuilt equations, page_needs_another_reading). The flag is set when the
    page holds mathematics that could not be rebuilt reliably.
    """
    lines = _page_lines(page)
    bars = _page_bars(page)
    found: list[dict] = []
    unreadable = bool(_BROKEN.search("".join(t for t, *_ in lines)))
    for left, right, column in _columns(lines, page.rect.width):
        equations, needs_other = _column_equations(column, bars, left, right)
        found.extend(equations)
        unreadable = unreadable or needs_other
    return found, unreadable


def equations_from_layout(pdf_path: Path, pages: set[int]) -> tuple[list[dict], set[int]]:
    """
    Rebuild the equations on `pages` (1-based). Returns (equations, pages that
    still need reading from an image). A page that yields nothing at all is in
    the second set: it was flagged as holding equations, so silence is not success.
    """
    import fitz

    equations: list[dict] = []
    unresolved: set[int] = set()
    with fitz.open(pdf_path) as doc:
        for number in sorted(pages):
            found, needs_other = page_equations(doc[number - 1])
            equations.extend({"page": number, **f} for f in found)
            if needs_other or not found:
                unresolved.add(number)
    return equations, unresolved
