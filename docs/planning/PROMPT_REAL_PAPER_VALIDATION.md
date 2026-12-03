# Agent Prompt — Real-Paper Validation Run

**Purpose:** Validate the Strategy Engineering extraction pipeline against real papers before opening the Phase Completion Gate.
**Read first:** `docs/spec/PROJECT_SPEC.md`, `AGENTS.md`, `docs/spec/STRATEGY_SCHEMA.md`, `docs/planning/SEED_CORPUS.md`, `docs/strategy_phase_review.md`

---

## Before You Start

Apply these three prompt fixes before running any extraction. Do not skip this step — these are known issues identified in the phase review that will cause specs to fail human review if not fixed first.

**Fix 1 — Call 2 prompt (`llm/prompts/strategy/extraction_*.txt`)**
Add to the formula instruction:
> "Copy the formula exactly as it appears in the paper. Do not simplify, rewrite, or normalise it."

**Fix 2 — Call 2 prompt, inferred rules section**
Add to the evidence instruction:
> "For inferred rules, copy the exact sentence from the paper that supports your interpretation into the evidence field. A paraphrase is not acceptable."

**Fix 3 — Call 3 prompt (`llm/prompts/strategy/validation.txt`)**
Add before the completeness classification instruction:
> "Before classifying completeness, ask: does the paper provide implementable parameters for entry, exit, and sizing? If any of these three are absent or described only in general terms without specific values or formulas, do not classify as complete_strategy. If entry and exit are both absent or model-dependent with no mechanical rule, classify as research_only."

Confirm the prompt files are updated before proceeding.

---

## Task

Run the real-LLM extraction pipeline against the six seed papers in `docs/planning/SEED_CORPUS.md` in the specified order. Review each spec before moving to the next. Report findings after each paper.

---

## Paper-by-Paper Instructions

### Paper 1 — Zarattini & Antonacci (arXiv: 2412.14361)

**Step 1 — Acquire and process**
```bash
quantforge research add --source arxiv --id 2412.14361
quantforge research acquire --paper-id <id>
quantforge research process --paper-id <id>
```

**Step 2 — Inspect sections.json**
Before running extraction, open `sections.json` for this paper and report:
- How many sections were detected?
- Were any sections filtered by the quality filter (under 200 chars)?
- Are the core sections present: Abstract, Introduction, Methodology/Strategy, Results?

Do not proceed to extraction if section detection is very poor (fewer than 4 usable sections). Report the issue instead.

**Step 3 — Run extraction**
```bash
QUANTFORGE_REAL_LLM=1 python3 -m pytest tests/strategy/test_real_llm.py -v -s -k "zarattini"
```
Or via CLI if a direct extraction command exists:
```bash
quantforge strategy extract <paper_id>
```

**Step 4 — Report extraction audit**
From the spec file, report the `extraction_audit` block:
- Routing map (which sections mapped to which pillars)
- Sections filtered (too short)
- Token usage per call and total
- Any formula_quality flags

**Step 5 — Review the spec**
```bash
quantforge strategy review show <strategy_id> --output-file review_paper1.md
```
Check against the six-point checklist manually:
1. Every rule has a provenance label?
2. Every inferred rule has evidence (a direct quote, not a paraphrase)?
3. No quantforge_added rules in the base spec?
4. Missing pillars recorded, not skipped?
5. Completeness classification matches actual coverage?
6. Methodology assessment consistent with extracted content?

**Step 6 — Decision**
- If all six points pass: `quantforge strategy review approve <strategy_id>`
- If any fail: `quantforge strategy review reject <strategy_id>` with specific notes. Stop and report what failed before continuing to Paper 2.

**Report after Paper 1:**
- Sections detected and filtered count
- Token usage (actual vs 20,000 budget)
- Pillars extracted vs absent
- Checklist result — pass or fail with specific issues
- Whether the spec was approved or rejected and why

---

### Paper 2 — Moskowitz, Ooi, Pedersen (TSMOM)

Acquire the PDF manually if SSRN acquisition is not available. Place it at the expected filesystem path and register it in the database with the correct metadata before running extraction.

DOI: `10.1016/j.jfineco.2011.11.003`
SSRN ID: `1720139`

Follow the same steps as Paper 1. Additional check: confirm that volatility-scaled position sizing (the core sizing mechanism of TSMOM) is captured in Pillar 5 with provenance `explicit` and a source reference to the specific section.

---

### Paper 3 — Wood, Roberts, Zohren (arXiv: 2105.13727)

Follow the same steps as Paper 1. Additional checks:
- Pillar 1 (Market Regime) should be present — confirm the bull/bear regime detection is captured.
- Pillar 5 (Sizing) should reflect the volatility-targeting approach.
- If regime rules appear in Pillar 4 (Entry) instead, that is a cross-pillar leakage — record it and check whether Call 3 flagged it.

---

### Paper 4 — Martin (arXiv: 2101.01006)

Expected: `entry_focused`. Position sizing and risk management expected to be absent.

Additional checks:
- Confirm Pillar 5 (Position Sizing) is recorded as `absent` with a `missing_note` explaining what is missing.
- Confirm Pillar 6 (Risk Management) is recorded as `absent`.
- Confirm neither pillar has invented rules. If any rule appears in these pillars with provenance `explicit` or `inferred`, that is a hallucination — reject the spec and report it.

---

### Paper 5 — Roncalli (arXiv: 1403.4069)

Formula-heavy paper. Primary test for formula extraction fidelity.

Additional checks:
- Inspect `formula_quality` flags in the extraction audit for each section.
- For every rule that has a `formula` field: does it match the formula as it appears in the paper PDF? Open the PDF and compare.
- If any formula has been paraphrased or normalised, the rule must be `inferred` not `explicit`. If it is marked `explicit` with a paraphrased formula, reject and report as a prompt failure.

---

### Paper 6 — Wood, Giegerich, Roberts, Zohren (arXiv: 2112.08534)

Boundary classification test. Entry is model-based (transformer), not mechanical.

Additional checks:
- Completeness class must NOT be `complete_strategy`. Acceptable: `entry_focused` or `research_only`.
- If the entry rule has a `formula` field with a mechanical-looking expression (e.g. a moving average crossover), that is a hallucination — reject and report.
- Pillar 9 (Backtesting Methodology) should be the most detailed pillar. Confirm it captures data source, date range, and execution assumptions.

---

## After All Six Papers

**Create one variant** to confirm variant management works end-to-end. Use the approved spec for Paper 1 or Paper 2 (whichever was cleanest).

```bash
quantforge strategy variant create <strategy_id> equal_weight_with_stop
```

Add at minimum:
- A `quantforge_added` position sizing rule (e.g. equal-weight across positions)
- A `quantforge_added` stop-loss rule

Confirm the base spec is unchanged after variant creation.

---

## Phase Gate Check

Report the final state against each gate requirement:

| Requirement | Result |
|---|---|
| At least 5 papers have approved base specs | |
| All approved specs pass the six-point checklist | |
| Token usage per paper within 20,000 token budget | |
| At least one variant exists with quantforge_added rules | |
| Prompt quality review completed | |
| Known limitations documented | ✅ strategy_phase_review.md |
| CLI workflows documented | ✅ docs/strategy_cli.md |

If all requirements are met: state "Phase 2 gate passed" and list the approved strategy_ids.
If any requirement is not met: state which failed and what is needed to close it.

---

## Rules for This Run

- Do not approve a spec that fails any checklist point. Reject it and document the failure.
- Do not modify extraction output manually to make a spec pass. Fix the prompt and re-extract.
- Do not run Papers 2–6 if Paper 1's spec is rejected and the cause is not understood.
- Do not run all six in batch. One at a time, review before proceeding.
- Report actual token usage for every paper — this is required for budget calibration.
- Do not claim the gate is passed unless all five requirements are confirmed with real output.
