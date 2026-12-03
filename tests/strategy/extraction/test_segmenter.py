# tests/strategy/extraction/test_segmenter.py

from quantforge.strategy.extraction.segmenter import segment_text

PAPER = """Title Of A Paper
Some Author
--- Page 1 ---
Abstract
We study a thing for many words in this abstract paragraph.
1
Introduction
Intro text that is long enough to count as a body paragraph.
1
--- Page 2 ---
2
Methods
2.1
Data Sources
We use data from a library.
2.2
Signals
The signal is defined by equation one.
--- Page 3 ---
3
Results
Table 1: Results
UP DAY
5
DOWN DAY
15
Alpha
2.05
15
DOWN DAY
3
--- Page 4 ---
4
Discussion
Discussion text here.
References
[1] A reference.
"""


def _by_heading(segments):
    return {s["heading"]: s["content"] for s in segments}


def test_splits_on_numbered_headings():
    headings = [s["heading"] for s in segment_text(PAPER)]
    assert headings == [
        "Front matter", "Abstract", "1 Introduction", "2.1 Data Sources",
        "2.2 Signals", "3 Results", "4 Discussion", "References",
    ]


def test_table_cells_and_page_numbers_are_not_headings():
    # "15\nDOWN DAY" and "5\nDOWN DAY" look like headings but break the outline.
    segs = _by_heading(segment_text(PAPER))
    assert "DOWN DAY" in segs["3 Results"]
    assert not any("DOWN DAY" in h for h in segs)


def test_bodyless_parent_heading_is_dropped():
    headings = [s["heading"] for s in segment_text(PAPER)]
    assert "2 Methods" not in headings


def test_page_markers_preserved_as_page_tags():
    segs = _by_heading(segment_text(PAPER))
    assert segs["1 Introduction"].startswith("[page 1]")
    assert "[page 2]" in segs["1 Introduction"]
    assert segs["3 Results"].startswith("[page 3]")


def test_content_excludes_heading_lines():
    segs = _by_heading(segment_text(PAPER))
    assert "Data Sources" not in segs["2.1 Data Sources"]


def test_too_few_headings_returns_empty():
    assert segment_text("Just prose.\n1\nOnly One\nbody\n2\nSecond\nbody\n") == []


def test_unstructured_text_returns_empty():
    assert segment_text("Full paper text. " * 100) == []


def test_dotted_journal_headings():
    text = "\n".join(
        f"{n} \nBody text of this section.\nMore body text."
        for n in ("1. Introduction", "2. Data", "2.1. Returns", "3. Results")
    )
    headings = [h for h in _by_heading(segment_text(text)) if h != "Front matter"]
    assert headings == ["1 Introduction", "2 Data", "2.1 Returns", "3 Results"]


def test_dotted_list_items_ignored_when_plain_headings_exist():
    text = PAPER + "\n4. Entry Criteria\nA list item, not a heading."
    assert not any("Entry Criteria" in h for h in _by_heading(segment_text(text)))


def test_style_with_more_headings_wins():
    body = "\nBody text of this section.\nMore body text."
    text = "\n".join(
        f"{h}{body}" for h in (
            "1. Introduction", "2. Data", "3. Method", "4. Results", "5. Conclusion",
            "1 TS item", "2 Yr Euro", "3 Yr Bond",
        )
    )
    assert "5 Conclusion" in _by_heading(segment_text(text))


def test_roman_numeral_headings_with_lettered_subsections():
    text = "\n".join([
        "--- Page 1 ---", "A Paper", "Abstract\u2014we study momentum.", "I. INTRODUCTION", "Body one.",
        "II. CHANGEPOINT DETECTION USING GAUSSIAN", "PROCESSES", "Body two.",
        "III. TRADING STRATEGY", "A. Strategy Definition", "Buy on a breakout.",
        "B. Back-testing", "Body.", "REFERENCES", "A. Smith, \u201cOn trends,\u201d",
        "X. Yan, \u201cLocality\u201d", "APPENDIX", "A. Dataset Details", "Contracts.",
    ])
    headings = [s["heading"] for s in segment_text(text)]
    assert headings == [
        "Front matter", "Abstract", "I Introduction",
        "II Changepoint Detection Using Gaussian Processes",
        "III-A Strategy Definition", "III-B Back-testing", "References",
        "Appendix-A Dataset Details",
    ]


def test_capitalised_headings_and_a_short_rule_survives():
    from quantforge.strategy.extraction.segmenter import merge_short_sections

    body = "Momentum has been studied for a long time by many authors. " * 5
    text = "\n".join(["--- Page 1 ---", "ABSTRACT", body, "BUY RULE",
                      "Buy when monthly price > 10-month SMA.", "SELL RULE",
                      "Sell and move to cash when monthly price < 10-month SMA.",
                      "--- Page 2 ---", "CONCLUSIONS", body])
    sections = segment_text(text)
    assert [s["heading"] for s in sections] == [
        "Front matter", "Abstract", "Buy Rule", "Sell Rule", "Conclusions"]
    merged = merge_short_sections(sections, 200)
    # The front matter is only a page marker and is left to the size filter.
    assert [s["heading"] for s in merged] == ["Front matter", "Abstract", "Conclusions"]
    assert "price > 10-month" in merged[2]["content"] and "price < 10-month" in merged[2]["content"]
