# src/quantforge/strategy/extraction/segmenter.py

"""
Heading-based re-segmentation of text.txt for strategy extraction.

The Research Phase section detector can mistake equation lines and table
cells for headings, merging whole chapters into one section. This module
rebuilds sections from the paper's own numbered headings ("3.1.1" followed
by "Entry Criteria") without touching the Research Phase output.

Deterministic, no LLM, no dependencies. A heading number is accepted only if
it is the next number in the document's outline (next sibling of the current
heading or any of its ancestors, or its first child). That rejects page
numbers, table cells, and equation numbers that happen to look like headings.
"""

from __future__ import annotations

import logging
import re
from collections import Counter
from typing import TypedDict

logger = logging.getLogger(__name__)

# Minimum numbered headings required before the segmentation is trusted.
MIN_NUMBERED_HEADINGS = 3

_PAGE_MARKER = re.compile(r"^--- Page (\d+) ---$")
_NUMBER_ONLY = re.compile(r"^(\d{1,2}(?:\.\d{1,2}){0,3})$")
_NUMBER_AND_TITLE = re.compile(r"^(\d{1,2}(?:\.\d{1,2}){0,3})\s+(\S.*)$")
# Journal style: "4. Summary statistics", "4.1. Explanatory returns".
_DOTTED_NUMBER_AND_TITLE = re.compile(r"^(\d{1,2}(?:\.\d{1,2}){0,3})\.\s+(\S.*)$")
_UNNUMBERED = re.compile(
    r"^(Abstract|References|Bibliography|Acknowledge?ments?|Appendix(?:\s+[A-Z])?)\b.*$",
    re.IGNORECASE,
)
_MAX_TITLE_CHARS = 90

# IEEE style: "III. TRANSFORMER ARCHITECTURES", subsections "A. Performance".
_ROMAN_HEADING = re.compile(r"^([IVX]{1,5})\.\s+([A-Z][^a-z]*)$")
_LETTER_HEADING = re.compile(r"^([A-H])\.\s+(\S.*)$")
_CAPITAL_HEADING = re.compile(r"^(?:[A-Z][^a-z]{4,78}[^a-z.,;:])$")
_MAX_HEADING_REPEATS = 3
_TRADE_WORDS = re.compile(r"\b(?:buy|sell|go short|entry|enter|exit|stop[- ]?loss|position siz\w+)\b", re.I)
_ROMANS = ("I II III IV V VI VII VIII IX X XI XII XIII XIV XV").split()


class SegmentDict(TypedDict):
    heading: str
    content: str


def _is_title(line: str) -> bool:
    """A heading title starts with a letter, is short, and is not a sentence."""
    line = line.strip()
    if not (3 <= len(line) <= _MAX_TITLE_CHARS):
        return False
    if not line[0].isalpha() or not line[0].isupper():
        return False
    return not line.endswith((".", ":", ","))


def _next_candidates(current: tuple[int, ...] | None) -> set[tuple[int, ...]]:
    """Heading numbers that may legally follow `current` in the outline."""
    if current is None:
        return {(1,)}
    candidates = {current + (1,)}
    for depth in range(1, len(current) + 1):
        candidates.add(current[: depth - 1] + (current[depth - 1] + 1,))
    return candidates


def _parse_numbered_heading(
    lines: list[str], i: int, one_line: re.Pattern[str], number_alone: bool
) -> tuple[tuple[int, ...], str, int] | None:
    """
    Try to read a numbered heading at line i.

    Returns (number, title, lines_consumed) or None.
    Supports "3.1.1" on its own line with the title on the next line, and
    "3.1.1 Entry Criteria" on one line.
    """
    line = lines[i].strip()
    m = _NUMBER_ONLY.match(line)
    if number_alone and m and i + 1 < len(lines) and _is_title(lines[i + 1]):
        return tuple(int(p) for p in m.group(1).split(".")), lines[i + 1].strip(), 2
    m = one_line.match(line)
    if m and _is_title(m.group(2)):
        return tuple(int(p) for p in m.group(1).split(".")), m.group(2).strip(), 1
    return None


def segment_text(text: str) -> list[SegmentDict]:
    """
    Split paper text into sections at its numbered headings.

    Every numbering style (plain, dotted, Roman) is tried and the one that
    finds the most headings wins (plain, then dotted, on a tie): stray
    appendix lines can look like a few plain headings in a dotted paper, and
    dotted list items occur in plain ones. Returns [] when none finds enough,
    so the caller can keep the original sections.json.
    """
    plain = _segment(text, _NUMBER_AND_TITLE, number_alone=True)
    dotted = _segment(text, _DOTTED_NUMBER_AND_TITLE, number_alone=False)
    roman = _segment_roman(text)
    segments, numbered = max((plain, dotted, roman), key=lambda found: found[1])
    if not segments:
        segments = _segment_capitals(text)
    if segments and not numbered:
        logger.info("Segmenter: rebuilt %d sections from capitalised headings", len(segments))
    elif not segments:
        logger.info(
            "Segmenter: only %d numbered headings found — keeping sections.json",
            numbered,
        )
    else:
        logger.info(
            "Segmenter: rebuilt %d sections from %d numbered headings",
            len(segments), numbered,
        )
    return segments


def _segment(
    text: str, one_line: re.Pattern[str], *, number_alone: bool
) -> tuple[list[SegmentDict], int]:
    """Segment with one heading style; returns (segments, numbered headings)."""
    """
    Split paper text into sections at its numbered headings.

    Page markers ("--- Page N ---") are kept in the content as "[page N]" so
    the extractor can cite real page numbers. The first section's content is
    prefixed with the page it starts on.

    Returns [] when fewer than MIN_NUMBERED_HEADINGS headings are found, so
    the caller can keep the original sections.json.
    """
    lines = text.splitlines()
    # (heading, start_line, content_start_line)
    boundaries: list[tuple[str, int, int]] = []
    current: tuple[int, ...] | None = None
    numbered = 0
    first_boundary_seen = False

    i = 0
    while i < len(lines):
        parsed = _parse_numbered_heading(lines, i, one_line, number_alone)
        if parsed is not None:
            number, title, consumed = parsed
            if number in _next_candidates(current):
                current = number
                numbered += 1
                boundaries.append((f"{'.'.join(map(str, number))} {title}", i, i + consumed))
                i += consumed
                first_boundary_seen = True
                continue
        else:
            name = lines[i].strip()
            is_abstract = name.lower() == "abstract"
            # Unnumbered headings are bare short lines. "Abstract" must come
            # before numbering starts; "References" etc. only after it.
            if (
                _UNNUMBERED.match(name)
                and len(name) <= 30
                and ((is_abstract and not first_boundary_seen)
                     or (not is_abstract and current is not None))
            ):
                boundaries.append((name.title(), i, i + 1))
                first_boundary_seen = True
        i += 1

    if numbered < MIN_NUMBERED_HEADINGS:
        return [], numbered
    return _build(lines, boundaries), numbered


def _segment_capitals(text: str) -> list[SegmentDict]:
    """
    Segment an unnumbered paper at its headings set in capitals ("BUY RULE").
    Lines repeated through the document are running heads, not headings.
    Needs MIN_NUMBERED_HEADINGS of them.
    """
    lines = text.splitlines()
    repeats = Counter(line.strip() for line in lines)
    boundaries = [
        (line.strip().title(), i, i + 1)
        for i, line in enumerate(lines)
        if _CAPITAL_HEADING.match(line.strip())
        and re.search(r"[A-Z]{4}", line)
        and repeats[line.strip()] <= _MAX_HEADING_REPEATS
    ]
    if len(boundaries) < MIN_NUMBERED_HEADINGS:
        return []
    return _build(lines, boundaries)


def merge_short_sections(sections: list[dict], min_chars: int) -> list[dict]:
    """
    Join a section too short to survive the size filter onto the next one (the
    previous one for the last), heading included, when it speaks of trading. A
    whole rule can be that short ("BUY RULE: buy when price > average");
    filtering it out would lose it. Other short fragments are left to the
    filter. Returns new dicts.
    """
    out: list[dict] = []
    carried = ""
    for section in sections:
        content = section.get("content", "")
        title = section.get("heading") or section.get("title") or ""
        if len(content) < min_chars and _TRADE_WORDS.search(f"{title}\n{content}"):
            carried += f"{title}\n{content}\n".lstrip("\n")
            continue
        out.append({**section, "content": carried + content} if carried else section)
        carried = ""
    if carried:
        if not out:
            return sections
        out[-1] = {**out[-1], "content": f"{out[-1].get('content', '')}\n{carried.rstrip()}"}
    return out


def _segment_roman(text: str) -> tuple[list[SegmentDict], int]:
    """
    Segment at Roman-numeral headings with lettered subsections.

    Numerals and letters are accepted only in sequence, which rejects author
    initials in the reference list. Needs MIN_NUMBERED_HEADINGS numerals.
    """
    lines = text.splitlines()
    boundaries: list[tuple[str, int, int]] = []
    romans = numbered = 0
    parent = ""          # numeral or "Appendix" that letters belong to
    letter = "A"

    i = 0
    while i < len(lines):
        line = lines[i].strip()
        main = _ROMAN_HEADING.match(line)
        sub = _LETTER_HEADING.match(line)
        if main and romans < len(_ROMANS) and main.group(1) == _ROMANS[romans]:
            title, used = main.group(2).strip(), 1
            following = lines[i + 1].strip() if i + 1 < len(lines) else ""
            # a long title wraps onto a second all-capitals line
            if len(following) > 3 and following.isupper() and not _PAGE_MARKER.match(following):
                title, used = f"{title} {following}", 2
            parent, letter = main.group(1), "A"
            romans += 1
            numbered += 1
            boundaries.append((f"{parent} {title.title()}", i, i + used))
            i += used
            continue
        if parent and sub and sub.group(1) == letter and _is_title(sub.group(2)):
            numbered += 1
            boundaries.append((f"{parent}-{letter} {sub.group(2).strip()}", i, i + 1))
            letter = chr(ord(letter) + 1)
        elif line.startswith("Abstract\u2014") and not boundaries:
            boundaries.append(("Abstract", i, i))
        elif line in ("REFERENCES", "APPENDIX") and romans:
            parent, letter = ("Appendix", "A") if line == "APPENDIX" else ("", "A")
            boundaries.append((line.title(), i, i + 1))
        i += 1

    if romans < MIN_NUMBERED_HEADINGS:
        return [], 0
    return _build(lines, boundaries), numbered


def _build(lines: list[str], boundaries: list[tuple[str, int, int]]) -> list[SegmentDict]:
    """Cut the text into sections at (heading, start_line, content_line) boundaries."""
    # Front matter (title, authors) before the first boundary.
    segments: list[SegmentDict] = []
    first_start = boundaries[0][1]
    front = _render(lines[:first_start], _page_at(lines, 0))
    if front.strip():
        segments.append({"heading": "Front matter", "content": front})

    for n, (heading, _start, content_start) in enumerate(boundaries):
        end = boundaries[n + 1][1] if n + 1 < len(boundaries) else len(lines)
        content = _render(lines[content_start:end], _page_at(lines, content_start))
        if content.count("\n") == 0:
            # Parent heading with no body of its own ("2 Data" before "2.1 ...").
            logger.debug("Segmenter: dropping body-less heading %r", heading)
            continue
        segments.append({"heading": heading, "content": content})

    return segments


def _page_at(lines: list[str], line_index: int) -> int:
    """Page number in effect at a given line (last page marker at/before it)."""
    page = 1
    for line in lines[: line_index + 1]:
        m = _PAGE_MARKER.match(line.strip())
        if m:
            page = int(m.group(1))
    return page


def _render(lines: list[str], start_page: int) -> str:
    """Join lines, converting page markers to '[page N]' and dropping blanks."""
    out: list[str] = [f"[page {start_page}]"]
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        m = _PAGE_MARKER.match(stripped)
        out.append(f"[page {m.group(1)}]" if m else stripped)
    return "\n".join(out)
