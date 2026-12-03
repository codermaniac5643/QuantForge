# QuantForge — Strategy Engineering Seed Corpus

**Document:** `SEED_CORPUS.md`
**Purpose:** Pre-vetted papers for seeding the corpus before automated discovery runs. Add these before running `quantforge research discover` to avoid token spend on filtering known-good papers through the scoring pipeline.
**Status:** Ready for acquisition

---

## How to Use This File

For each paper below, run:

```bash
quantforge research add --source arxiv --id <arxiv_id>
# or for non-arXiv:
quantforge research add --source ssrn --doi <doi>
```

After adding, skip scoring and go straight to acquisition:

```bash
quantforge research acquire --paper-id <paper_id>
quantforge research process --paper-id <paper_id>
```

These papers are pre-approved. Do not run them through the LLM scoring pipeline — that budget is better spent on extraction.

---

## Tier 1 — Complete Strategies

All nine pillars expected to be present. Use these first to verify the full extraction pipeline works end-to-end.

---

### Paper 1

```json
{
  "title": "A Century of Profitable Industry Trends",
  "authors": ["Carlo Zarattini", "Gary Antonacci"],
  "arxiv_id": "2412.14361",
  "source": "arxiv",
  "pdf_url": "https://arxiv.org/pdf/2412.14361",
  "year": 2024,
  "strategy_type": "trend_following",
  "asset_class": "equities",
  "universe": "48 US industry portfolios, 1926–2024",
  "expected_completeness": "complete_strategy",
  "extraction_notes": "Entry criteria, position sizing, and exit criteria explicitly described in separate sections. Good first paper — straightforward section structure. Refining paper (arXiv 2412.14361) also available as a companion."
}
```

---

### Paper 2

```json
{
  "title": "Time Series Momentum",
  "authors": ["Tobias J. Moskowitz", "Yao Hua Ooi", "Lasse Heje Pedersen"],
  "doi": "10.1016/j.jfineco.2011.11.003",
  "source": "ssrn",
  "ssrn_id": "1720139",
  "year": 2012,
  "strategy_type": "time_series_momentum",
  "asset_class": "futures",
  "universe": "58 liquid futures contracts across equities, fixed income, currencies, commodities",
  "expected_completeness": "complete_strategy",
  "extraction_notes": "Foundational TSMOM paper. Entry, volatility-scaled position sizing, and exit rules all explicitly stated. Treat as the benchmark extraction — if the pipeline produces a clean spec here, it is working correctly."
}
```

---

### Paper 3

```json
{
  "title": "Slow Momentum with Fast Reversion: A Trading Strategy Using Deep Learning and Changepoint Detection",
  "authors": ["Kieran Wood", "Stephen Roberts", "Stefan Zohren"],
  "arxiv_id": "2105.13727",
  "source": "arxiv",
  "pdf_url": "https://arxiv.org/pdf/2105.13727",
  "year": 2021,
  "strategy_type": "momentum_mean_reversion_hybrid",
  "asset_class": "futures",
  "universe": "Commodity futures, managed futures context",
  "expected_completeness": "complete_strategy",
  "extraction_notes": "Explicit position sizing and regime-conditional behavior. Tests Pillar 1 (regime) and Pillar 5 (sizing) extraction. Oxford-Man Institute paper — high methodology quality."
}
```

---

## Tier 2 — Partial Strategies

Critical pillars missing. Use these to verify that absent pillars are recorded correctly and not silently skipped or invented.

---

### Paper 4

```json
{
  "title": "Design and Analysis of Momentum Trading Strategies",
  "authors": ["Richard J. Martin"],
  "arxiv_id": "2101.01006",
  "source": "arxiv",
  "pdf_url": "https://arxiv.org/pdf/2101.01006",
  "year": 2021,
  "strategy_type": "momentum_signal_design",
  "asset_class": "equities",
  "universe": "Various — paper is analytical rather than universe-specific",
  "expected_completeness": "entry_focused",
  "expected_missing": ["position_sizing", "risk_management"],
  "extraction_notes": "Entry signal formulas explicit and detailed. Sizing discussed but not fully specified. Good test that the pipeline records sizing as absent rather than inventing a default. Expect a quantforge_added variant to be needed before backtesting."
}
```

---

### Paper 5

```json
{
  "title": "Momentum Strategies with L1 Filter",
  "authors": ["Thierry Roncalli"],
  "arxiv_id": "1403.4069",
  "source": "arxiv",
  "pdf_url": "https://arxiv.org/pdf/1403.4069",
  "year": 2014,
  "strategy_type": "trend_following",
  "asset_class": "multi_asset",
  "universe": "Various asset classes",
  "expected_completeness": "entry_focused",
  "expected_missing": ["position_sizing", "exit", "risk_management"],
  "extraction_notes": "Formula-heavy paper — explicit mathematical expressions throughout. Primary test for formula extraction quality and formula_quality flagging. Expect degraded formula regions given LaTeX complexity. If formula fields come back garbled, they must be marked inferred with evidence, not explicit."
}
```

---

## Tier 3 — Boundary Cases

Use these to test classification edge cases and model-based entry handling.

---

### Paper 6

```json
{
  "title": "Trading with the Momentum Transformer: An Intelligent and Interpretable Architecture",
  "authors": ["Kieran Wood", "Sven Giegerich", "Stephen Roberts", "Stefan Zohren"],
  "arxiv_id": "2112.08534",
  "source": "arxiv",
  "pdf_url": "https://arxiv.org/pdf/2112.08534",
  "year": 2022,
  "strategy_type": "deep_learning_momentum",
  "asset_class": "futures",
  "universe": "Commodity futures",
  "expected_completeness": "entry_focused",
  "expected_missing": ["position_sizing", "exit", "risk_management", "market_eligibility"],
  "extraction_notes": "Entry is model-based (transformer architecture), not a mechanical rule. Tests how the extractor handles non-mechanical signals — the entry rule should be described accurately as model-dependent, not forced into a formula. Backtesting methodology section (Pillar 9) is explicit and detailed. Likely classifies as entry_focused or research_only boundary — let the pipeline decide, do not pre-assign."
}
```

---

## Extraction Order

Run in this order. Each tier validates a different part of the pipeline before the next:

| Order | Paper | What it validates |
|---|---|---|
| 1 | Zarattini & Antonacci (2412.14361) | Full pipeline, all pillars, clean structure |
| 2 | Moskowitz et al. (TSMOM) | Complete spec, volatility sizing, benchmark |
| 3 | Wood et al. (2105.13727) | Regime pillar, hybrid strategy type |
| 4 | Martin (2101.01006) | Missing sizing — absent recording |
| 5 | Roncalli (1403.4069) | Formula extraction quality |
| 6 | Wood et al. (2112.08534) | Model-based entry, boundary classification |

Do not run all six in batch before reviewing Paper 1's spec manually. Confirm the extraction output is accurate before proceeding to Paper 2.

---

## Phase Gate Requirement

The Strategy Engineering Phase Completion Gate requires at least five approved base specs. These six papers are sufficient to meet that requirement if extraction quality is good.

If a paper produces a rejected spec after review, do not replace it with an automated discovery result — diagnose the extraction failure first.

---

## Notes for the Agent

- Do not run these papers through the LLM scoring pipeline. They are pre-approved.
- Do not modify acquisition limits to bypass weekly caps — space acquisitions if needed.
- After each extraction, record actual `formula_quality` values in the extraction audit.
- After Paper 1 is extracted and reviewed, report the spec quality before continuing.
- If `sections.json` for any paper has poor heading detection (all sections in one block), log it and use the `text.txt` fallback — do not silently skip the paper.
