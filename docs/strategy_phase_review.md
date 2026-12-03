# docs/strategy_phase_review.md
# Strategy Engineering — Phase Review

**Document:** `strategy_phase_review.md`  
**Phase:** Strategy Engineering (Phase 2)  
**Review date:** November 2026  
**Status:** Phase complete — pending real-paper validation gate

---

## 1. What Was Built

The Strategy Engineering phase extracted structured `StrategySpecification` objects from academic research papers using a three-call LLM pipeline. The full implementation spans:

| Milestone | Deliverable |
|-----------|-------------|
| M12 — Data Models & DB | `StrategySpecification`, `RuleObject`, enums, `strategy_specifications` table |
| M13 — LLM Extraction | Router → Extractor → Validator pipeline with section quality filter, audit block |
| M14 — Spec Writer | Post-extraction provenance checks, atomic file write, DB persistence, versioning |
| M15 — Review Workflow | Six-point checklist, approve/reject service, CLI |
| M16 — Variant Management | `VariantService`, `StrategyVariant` model, variant CLI |
| M17 — CLI and Reports | `extract single/batch`, `status`, `report`, `strategy_cli.md` |
| M18 — Integration Tests | End-to-end workflow tests, DB constraint tests, real LLM opt-in suite |

**Total tests:** 752 passing (as of M17 completion). No real LLM calls in the default suite.

---

## 2. Architecture Decisions and Rationale

### 2.1 Three-call LLM structure

The pipeline uses three distinct LLM calls per paper:

1. **Router (Call 1):** Given section headings and content, map each pillar to relevant section indices.
2. **Extractor (Call 2):** Given routed sections, extract rules per pillar group. Groups reduce total tokens and prevent context overload.
3. **Validator (Call 3):** Cross-check for pillar leakage, classify completeness, produce methodology assessment.

**Why three calls:** A single call cannot reliably handle nine pillars without confusion and cross-contamination. Separating routing from extraction reduces hallucinated section references. The validator adds a check on the extraction output rather than trusting it blindly.

### 2.2 Section quality filter

Sections with fewer than `min_section_chars` (default 200) characters are skipped before routing. This prevents TOC entries, page headers, figure captions, and other false positives from occupying router context.

### 2.3 Full-text fallback

When `sections.json` has no usable headings, the pipeline chunks the full text and treats each chunk as a section. This is a worst-case fallback; extraction quality degrades significantly on unstructured text.

### 2.4 Provenance enforcement

Post-extraction, before any spec is written to disk:
- Every rule must have a provenance label.
- Every `inferred` rule must have an `evidence` field.
- No `quantforge_added` rule may appear in a base spec.

Violations raise `ProvenanceCheckError` and prevent the write. This is non-negotiable per the project spec.

### 2.5 Partial draft on budget exhaustion

If the budget is exhausted mid-extraction, the pipeline saves whatever has been assembled as a `draft` with `is_partial=True`. Missing pillars are recorded. The spec can be completed by re-running with a higher budget (which creates version 2 and supersedes version 1).

---

## 3. Known Limitations

### 3.1 Prompt quality and LLM hallucination

> [!WARNING]
> The extraction prompts have been designed but not yet validated against real papers. The following known failure modes are anticipated.

**L1 — Cross-pillar leakage:** The LLM frequently places exit rules in the entry_signal pillar and risk management rules in position_sizing. The validator (Call 3) checks for this, but cannot reliably correct it — it only flags. **Mitigation planned:** add a leakage correction step in the validator prompt.

**L2 — Over-inferred rules:** When the paper is ambiguous, the LLM tends to produce `inferred` rules with weak evidence strings that do not actually quote the paper. The six-point review checklist requires a human to verify this. **Mitigation:** tighten the prompt to require a direct quote from the paper text in `evidence`.

**L3 — Completeness misclassification:** Papers that describe methodology in prose rather than explicit rules are frequently misclassified as `complete_strategy` when they are `research_only`. **Mitigation:** add checklist check 5 enforcement before approve; it currently flags but does not block.

**L4 — Section boundary misidentification:** The router sometimes routes an entire paper to a single pillar when the paper has minimal section structure. Combined with the section size guard, this can result in routing the same content multiple times. **Mitigation:** add deduplication of section content in the router output.

**L5 — Formula extraction:** Formulas expressed in LaTeX or pseudocode are frequently paraphrased rather than reproduced faithfully. The `formula` field should contain the exact expression from the paper; the LLM often normalises it. **Mitigation:** in the prompt, explicitly instruct the LLM to copy the formula verbatim.

### 3.2 Section processing upstream quality

Extraction quality depends directly on the quality of `sections.json`. The chunker fixes applied in M13 (TOC filtering, false-positive suppression) are necessary but not sufficient. Papers with:
- No section headings (runs of text without headers)
- Heavily image-based sections
- Multi-column layouts

...will produce degraded extraction quality even after the quality filter.

### 3.3 Budget calibration

The default per-paper budget (20,000 tokens) has not been validated against real papers. Papers with long methodology sections or many subsections may exhaust the budget mid-extraction. The partial-draft recovery handles this gracefully, but the resulting spec will be incomplete.

**Recommended first action:** run opt-in tests on five real papers and measure actual token consumption per paper. Adjust `config/strategy.json` accordingly.

### 3.4 Validation call reliability

Call 3 (Validator) depends on a coherent extraction output from Call 2. If Call 2 produces malformed JSON that is partially repaired by the pipeline, the validator may operate on incomplete data. Currently the validator logs a warning and produces a best-effort assessment. A stricter mode (fail on parse error) is not implemented.

---

## 4. Prompt Improvement Notes

Based on design review (not yet empirical validation):

| Issue | Current behaviour | Recommended improvement |
|-------|-------------------|------------------------|
| Leakage | Flagged by validator; not corrected | Add a correction pass to the validator prompt: "If you find a rule in the wrong pillar, move it." |
| Evidence quality | LLM writes paraphrases | Require direct quotes: "Copy the sentence from the paper that supports this rule." |
| Formula fidelity | LLM rewrites formulas | "Copy the formula exactly as it appears. Do not simplify or rewrite." |
| `research_only` misclassification | LLM over-classifies as `complete_strategy` | Add a forcing question: "Does the paper provide implementable parameters for entry, exit, and sizing? If not, classify as `research_only`." |
| `source_ref` accuracy | LLM invents page numbers | "Use only the section heading and page number as stated in the provided section metadata." |

---

## 5. Next-Phase Requirements

Before Phase 3 (Backtesting) can begin, the following must be true:

| Requirement | Status |
|-------------|--------|
| At least five papers have approved base specifications | ⏳ Requires real-LLM opt-in run |
| All approved specs pass the six-point review checklist | ⏳ Depends on above |
| Token usage per paper is within configured budget | ⏳ Requires measurement |
| At least one variant exists with `quantforge_added` rules | ⏳ Requires real approved spec |
| Prompt quality review completed | ⏳ Requires human review of extracted specs |
| Known limitations documented | ✅ This document |
| CLI workflows documented | ✅ `docs/strategy_cli.md` |

**To trigger the Phase 3 gate:** run `QUANTFORGE_REAL_LLM=1 python3 -m pytest tests/strategy/test_real_llm.py -v -s` against at least five real processed papers, review the extracted specs using `quantforge strategy review show`, and approve five specs using `quantforge strategy review approve`.

---

## 6. DB Integrity Verification

The following constraints are enforced at the database level and verified by integration tests:

| Constraint | Table | Verified |
|------------|-------|---------|
| `(paper_id, version, variant)` unique | `strategy_specifications` | ✅ |
| `paper_id` FK to `papers.id` | `strategy_specifications` | ✅ |
| Status enum restricted to `draft | under_review | approved | rejected | superseded` | SQLAlchemy SAEnum | ✅ |
| Version increments on re-extraction | Repository `next_version()` | ✅ |
| Previous records superseded on re-extraction | `SpecWriter.write()` | ✅ |
| Variant records never overwrite base spec JSON | `VariantService` | ✅ |
| `quantforge_added` rules blocked from base spec at write time | `SpecWriter.check_provenance()` | ✅ |

---

## 7. What This Phase Does Not Include

Per the project scope (AGENTS.md):

- **No backtesting** — Phase 3 is not yet designed.
- **No live trading or paper trading** — Future phase.
- **No ML components** — Not requested.
- **No dashboard or MCP server** — Deferred.
- **No broker integrations** — Future phase.

These are explicitly deferred to later phases and will be specified when Strategy Engineering is closed.
