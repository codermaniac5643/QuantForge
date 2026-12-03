# tests/strategy/extraction/test_layout_equations.py

import fitz

from quantforge.strategy.extraction.formulas import attach_formulas
from quantforge.strategy.extraction.layout_equations import (
    Bar,
    Char,
    equations_from_layout,
    rebuild_equation,
)

BASE = 100.0


def run(text, x, y=BASE, size=12.0):
    return [Char(x + i * size * 0.5, x + (i + 1) * size * 0.5, y, size, ch)
            for i, ch in enumerate(text)]


def sub(text, x, y=BASE):
    return run(text, x, y + 3, 7.0)


def sup(text, x, y=BASE):
    return run(text, x, y - 5, 7.0)


def test_subscripts_and_superscripts_on_one_symbol_stay_whole():
    chars = run("r", 0) + sub("t−1−i", 6) + sup("s", 6) + run("=x", 30)
    assert rebuild_equation(chars, []) == "r_{t−1−i}^{s} =x"


def test_nested_fraction():
    chars = (run("w=", 0) + run("5", 40, 80) + run("N", 40, 94)
             + run("σ", 40, 112))
    bars = [Bar(38, 48, 82), Bar(36, 52, 97)]
    assert rebuild_equation(chars, bars) == "w= ((5)/(N))/(σ)"


def test_operator_limits():
    chars = (run("v=", 0) + [Char(30, 42, BASE + 3, 18.0, "∑")]
             + run("i=0", 31, BASE + 11, 7.0) + run("∞", 34, BASE - 12, 7.0) + run("x", 46))
    assert rebuild_equation(chars, []) == "v= ∑_{i=0}^{∞} x"


def test_untrustworthy_equations_are_refused():
    assert rebuild_equation(run("r=ݎ", 0), []) is None       # broken math font
    assert rebuild_equation(run("m=max()", 0), []) is None       # contents lost
    assert rebuild_equation(run("abc", 0), []) is None           # no relation
    assert rebuild_equation(run("a=(b", 0), []) is None          # unbalanced
    cut_limit = run("v=", 0) + run("xyz", 20) + sub("m<", 40)
    assert rebuild_equation(cut_limit, []) is None               # limit cut at its relation
    in_limits_only = [Char(0, 12, BASE, 18.0, "∑")] + run("i=0", 1, BASE + 11, 7.0) + run("abcdef", 20)
    assert rebuild_equation(in_limits_only, []) is None


def test_numbered_equation_from_a_pdf_and_unresolved_pages(tmp_path):
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 100), "the estimate is computed as follows for every asset", fontsize=12)
    page.insert_text((200, 140), "v = a + b + c", fontsize=12)
    page.insert_text((500, 140), "(1)", fontsize=12)
    empty = doc.new_page()
    empty.insert_text((500, 140), "(2)", fontsize=12)             # a number with no equation
    path = tmp_path / "p.pdf"
    doc.save(path)
    equations, unresolved = equations_from_layout(path, {1, 2})
    assert [(e["page"], e["label"], e["formula"]) for e in equations] == [(1, "1", "v = a + b + c")]
    assert unresolved == {2}
    block = attach_formulas([{"heading": "A", "content": "[page 1]\nx"}], equations)
    assert "rebuilt from the layout of page 1" in block[0]["content"]
