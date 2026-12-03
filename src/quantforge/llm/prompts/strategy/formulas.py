# src/quantforge/llm/prompts/strategy/formulas.py
"""Prompt for transcribing formulas from images of PDF pages."""

FORMULAS_SYSTEM_PROMPT = (
    "You transcribe mathematics from images of research paper pages. You copy what is "
    "printed, character by character. You never correct, simplify, complete or infer."
)


def build_formulas_prompt(page_numbers: list[int]) -> str:
    """`page_numbers` are the PDF pages of the attached images, in order."""
    pages = ", ".join(map(str, page_numbers))
    return f"""The attached images are PDF pages {pages}, in that order.

Transcribe every mathematical formula and definition printed on them: numbered and
unnumbered display equations, and inline formulas that set a parameter value.

RULES:
1. Write each formula in plain text with Unicode symbols. Mark subscripts with _ and
   superscripts with ^, using braces for more than one character, e.g. r_{{t−1−i}}.
2. Copy every index, sign, constant and digit exactly. Read subscripts and superscripts
   with special care.
3. If any part is unreadable, set "legible" to false. Never guess it.
4. "context" is 8 to 15 consecutive words of ordinary prose printed just before the formula.
5. "parameters" lists numeric values the page states for symbols in the formula.
6. Skip tables, charts and reference lists. A page with no formulas contributes nothing.

Respond with JSON only:
{{"formulas": [{{"page": {page_numbers[0]}, "label": "1 (omit if unnumbered)",
"formula": "...", "defines": "what it computes, in the paper's words",
"context": "...", "parameters": [{{"name": "...", "value": "..."}}], "legible": true}}]}}"""
