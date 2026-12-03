# tests/strategy/extraction/test_pdf_checks.py

import fitz

from quantforge.strategy.extraction.pdf_checks import (
    annotate_split_numbers,
    equation_pages_without_formula,
    find_split_numbers,
    formulas_to_verify,
    unreliable_equation_pages,
)
from quantforge.strategy.extraction.postprocess import (
    relocate_analysis_rules,
)


def test_split_digits_are_rejoined_but_columns_are_not(tmp_path):
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((100, 100), "6", fontsize=10)
    page.insert_text((107.6, 100), "0", fontsize=10)   # small gap, two words
    page.insert_text((100, 200), "4", fontsize=10)
    page.insert_text((140, 200), "7", fontsize=10)     # table columns
    path = tmp_path / "p.pdf"
    doc.save(path)
    assert find_split_numbers(path) == {1: ["60"]}


def test_note_reaches_every_section_on_the_page():
    sections = [
        {"heading": "A", "content": "[page 1]\nalpha"},
        {"heading": "B", "content": "[page 2]\nbeta"},
        {"heading": "C", "content": "[page 2]\ngamma\n[page 3]"},
    ]
    out = annotate_split_numbers(sections, {2: ["60"]})
    assert ["Layout note" in s["content"] for s in out] == [False, True, True]
    assert "Layout note" not in sections[1]["content"]


def test_formulas_on_equation_pages_are_listed():
    text = "--- Page 1 ---\nprose only\n--- Page 2 ---\nx = y\n(1)\n--- Page 3 ---\nbad ݎൌ"
    pages = unreliable_equation_pages(text)
    assert pages == {2, 3}
    rules = [
        {"rule_id": "a", "formula": "x = y", "source_ref": "Section 1, pp.1-2"},
        {"rule_id": "b", "formula": "x", "source_ref": "Section 1, p.1"},
        {"rule_id": "c", "source_ref": "Section 1, p.3"},
    ]
    assert formulas_to_verify(rules, pages) == ["a (p.2)"]


def test_equation_pages_without_any_formula_are_reported():
    rules = [{"rule_id": "a", "formula": "x", "source_ref": "p.2"},
             {"rule_id": "b", "source_ref": "p.3"}]
    assert equation_pages_without_formula(rules, {2, 3}) == [3]


def test_analysis_is_moved_out_of_the_strategy():
    pillars = {
        "entry_signal": {"present": True, "rules": [
            {"rule_id": "e", "description": "d", "formula": "r = α + β x + ε"}]},
        "position_sizing": {"present": True, "rules": [
            {"rule_id": "s", "description": "Size by volatility", "formula": "40% / σ"}]},
        "backtesting": {"present": True, "rules": [
            {"rule_id": "v", "description": "The volatility model uses a center of mass of 60 days."},
            {"rule_id": "p", "description": "Study period 1965 to 2009."}]},
    }
    mods = [{"title": "Cross-sectional momentum regression benchmark"},
            {"title": "Transaction Costs and Rebalance Threshold"}]
    relocate_analysis_rules(pillars, mods)
    assert [r["rule_id"] for r in pillars["position_sizing"]["rules"]] == ["s", "v"]
    assert [r["rule_id"] for r in pillars["backtesting"]["rules"]] == ["p", "e"]
    assert pillars["entry_signal"]["present"] is False
    assert [m["title"] for m in mods] == ["Transaction Costs and Rebalance Threshold"]


def test_large_operator_font_marks_its_page(monkeypatch):
    import fitz

    from quantforge.strategy.extraction import layout_equations
    from quantforge.strategy.extraction.pdf_checks import display_equation_pages

    class Page:
        def __init__(self, font):
            self.font = font

        def get_text(self, kind):
            span = {"font": self.font, "text": "x"}
            return {"blocks": [{"lines": [{"spans": [span]}]}]}

    class Doc(list):
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(fitz, "open", lambda path: Doc([Page("CMR10"), Page("CMEX10")]))
    monkeypatch.setattr(layout_equations, "page_equations", lambda page: ([], False))
    assert display_equation_pages("paper.pdf") == {2}


def test_captioned_pictures_are_reported(tmp_path):
    import fitz

    from quantforge.strategy.extraction.pdf_checks import pictured_figures

    doc = fitz.open()
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 10, 10))
    page = doc.new_page()
    page.insert_text((72, 72), "Figure 7: Total Returns")
    page.insert_image(fitz.Rect(72, 100, 400, 400), pixmap=pix)
    page = doc.new_page()                       # caption, picture overleaf
    page.insert_text((72, 72), "Table 2 - Allocations")
    doc.new_page().insert_image(fitz.Rect(72, 100, 400, 400), pixmap=pix)
    page = doc.new_page()                       # caption of a table set in text
    page.insert_text((72, 72), "Table 3: Typed numbers")
    doc.new_page().insert_text((72, 72), "Ordinary body text.")
    path = tmp_path / "p.pdf"
    doc.save(path)

    assert pictured_figures(path) == [
        {"page": 1, "caption": "Figure 7: Total Returns"},
        {"page": 2, "caption": "Table 2 - Allocations"},
    ]
