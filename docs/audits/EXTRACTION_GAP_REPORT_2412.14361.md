# Extraction Gap Report and Fix Plan — arXiv 2412.14361

Compared: `docs/audits/PAPER_GROUND_TRUTH_2412.14361.md` (G-ids) and `research_library/8784b5a1-.../text.txt`
against `scratch/iterations/iter6_strategy_spec.json`. **No code changed in this step.**

The earlier "~42/45" score only checked whether each G-id appeared *somewhere*. A stricter read
(right pillar, no duplication, correct citation, gaps recorded, assessment consistent) finds more problems.
They are listed below, worst first.

---

## 1. Comparison: paper vs extraction

| Area | Paper contains | Extracted | Verdict |
|---|---|---|---|
| Entry (G-02..05) | eqs 1–4 | entry_1..4 | OK |
| Sizing (G-06..09) | eqs 5–7, 14-day vol, 200% cap | sizing_1..3 | OK |
| Exit (G-10..14) | eqs 8–12 | exit_1..5 | OK, but **duplicated** (see P1) |
| Cash / T-bills (G-15) | 1-month T-bills, 47% of days | portfolio_3 | Captured, **wrong citation** (P5) |
| Missing params n, k, TargetVol (G-16) | not stated | only as guard-2 flags and leakage notes; `missing_components` lists only regime/eligibility | **Not recorded** (P3) |
| Headline results (G-17) | 18.2% / Sharpe 1.39 (cited from [1]) | absent | Missing |
| Transaction costs (G-33) | not stated as a number; discussed qualitatively around line 261 | no note | Missing (needs a precise wording, see P3) |
| Data, splits, PIT, preprocessing (G-20..32) | Sec 2 | backtesting period_/pit_/preprocess_ | OK. Gap: "2000–2024 vs original 1926–2024" not noted (G-23). `pct_change(fill_method=None)` (G-30) not captured |
| Modifications 4.1–4.7 (G-40..53) | 7 modifications with parameters | 7 modifications | Present but **thin** (P6) |
| Results tables (G-60..63) | Alpha/Beta/Worst/Best | `metric_1..4`: "Report Alpha as a metric" | **Junk rules**, no values (P2) |
| Conclusion (G-65/66) | overfit, not generalisable | `reported_outcome` per modification | OK in modifications; **assessment is inconsistent** (P4) |
| Completeness class | mechanics present, core params absent | `complete_strategy` | Wrong |

---

## 2. Problems found (priority order)

**P1. Same rules repeated across pillars.** The exit block (bands, trailing stop, exit condition) appears
in both `exit` (exit_1..5) and `risk_management` (risk_1..5). The leverage cap and rescaling appear in both
`position_sizing` and `portfolio` (portfolio_1,2). The guard flagged the leakage in `notes`, but nothing
removes it. A reviewer sees 10 exit rules for 5 equations. Also asset universe is in both `asset_selection`
(universe_1..5) and `backtesting` (universe_1..3).

**P2. `backtesting` is bloated with non-rules.** 25 rules. `metric_1..4` ("Report Alpha…"),
`experiment_1..5` (a description of Section 5 contents) are not strategy rules. They restate results
sections the router sent to `backtesting` even though Section 5 is meant to be modification-only. The
real values (Tables 1,3,4,5) are not extracted. The text flattens the tables, so values would have to
come from a table-aware parse, not the LLM.

**P3. Missing information is not recorded.** `missing_notes` is empty in every pillar. Nothing says
`n`, `k`, `TargetVol`, transaction costs, slippage or the 1926 vs 2000 data start are not given.
Today this exists only indirectly (guard-2 flags, leakage notes). The strict reading of
the project's "evidence-first" rule is that absent parameters must be an explicit, reviewable record.
Also `market_regime` / `market_eligibility` have `missing_components` entries, fine, but mod_5 lists
`market_eligibility` as an affected pillar, which is a stretch.

**P4. Assessment contradicts the data.** Weakness text says "some split labels are not fully
evidence-supported". Guard evidence now exists for all four splits, so the validator is reasoning
from stale or partial input. `key_missing_components` is empty although n/k/TargetVol are missing.
`completeness_class` stays `complete_strategy`.

**P5. Wrong source_ref.** portfolio_3 (T-bill allocation) cites "Section 3.1.3, p.5". The text has
section 3.2 starting at line 198, before the T-bill sentence at line 200, so it belongs to **3.2**.
Needs checking for other refs across the 30 segments (probably the segment boundary, or the model
using an older section label).

**P6. Modifications lose the parameters that matter.** Compared with G-40..G-53:
- mod_1: drops "50 all-zero-signal days since 2000" and the grid (MA window 20–100, UP_DAY 5–20, DOWN_DAY 15–40).
- mod_2: drops "all-zero days fall from 50 to 2", and the tested windows 20/60/360 (present only in
  backtesting `experiment_4`).
- mod_3/mod_4: rationale (vol estimates unstable, short windows increase transaction costs) missing.
- mod_6: composite score is listed, but the number of excluded industries is not.

**P7. Rule IDs are not unique across the spec.** `universe_1..3` exist in both `asset_selection` and
`backtesting`. Anything keyed by `rule_id` alone (review sheet, variants, provenance reports) can mix them.

**P8. Run-to-run variance.** One run is evidence, not proof. Iteration 3 lost rules iteration 2 had.

---

## 3. Fix plan (before any code)

Each step lists where it lives, how it is verified, and whether it needs your decision.
Order is by value over risk. Strategy Engineering scope only; no Research Phase edits.

| # | Fix | Where | Type | Verify |
|---|---|---|---|---|
| 1 | **Deduplicate across pillars deterministically.** Where guard 2/leakage finds a rule with the same formula in two pillars, keep the one in its canonical pillar (bands, trailing stop → `exit`; leverage cap, rescaling → `position_sizing`; universe → `asset_selection`) and drop the other, recording the drop in `extraction_audit`. | new step in `guards.py` or a small `dedupe.py`, called from `pipeline.py` | deterministic, zero LLM | test with iter6 spec: exit 5 / risk 0, sizing 3 / portfolio 1 |
| 2 | **Stop the model emitting results-section scaffolding as rules.** Prompt rule: backtesting rules must be protocol (data, splits, costs, PIT), never "report metric X" or "evaluate method Y". Remove Sec 5 indices from `backtesting` routing the same way chapter exclusion works for modifications. | `extraction.py` prompt, `pipeline.effective_map` | prompt + deterministic | backtesting rule count falls to ~16; no `metric_*`/`experiment_*` |
| 3 | **Record absent parameters.** Deterministic pass: for every formula variable guard 2 flags as undefined (`n`, `k`, `TargetVol`, `Exposure`), write a `missing_note` on the pillar and a `missing_components` entry with reason "not specified in paper". Add transaction-cost/slippage/data-start checks by searching `text.txt` for cost terms and recording "stated qualitatively only" vs "not found". | `guards.py` (new `build_missing_notes`), `pipeline._build_spec` | deterministic | iter6 spec gains entries for n, k, TargetVol, costs |
| 4 | **Feed the validator the corrected facts** (split evidence status, missing parameters, deduped rules) and let a deterministic rule cap completeness: if core formula parameters are missing, `complete_strategy` → needs a decision (see Decision A). | `validator.py`, `validation.py` prompt, `pipeline.py` | prompt + deterministic | assessment no longer claims unsupported splits; key_missing_components non-empty |
| 5 | **Fix citations deterministically.** After extraction, verify each rule's quoted `source_ref` section against the segment that actually contains the rule's text (match formula/description words against segment content); rewrite the section label (and page) to the matching segment. | new `citations.py` or part of `guards.py` | deterministic | portfolio_3 → "Section 3.2, p.5" |
| 6 | **Richer modification extraction.** Extend the modifications prompt: capture numeric parameters, grids, counts and the paper's rationale verbatim; add a `parameters` / `rationale` field to `ModificationObject` (schema change, see Decision B). | `extraction.py`, `spec.py`, `docs/spec/STRATEGY_SCHEMA.md` | prompt + schema | mod_1 keeps "20–100", mod_2 keeps "50 → 2" |
| 7 | **Unique rule IDs.** Namespace ids per pillar when merging (`backtesting.universe_1`) or renumber on build. | `pipeline._build_spec` | deterministic | no duplicate ids; test added |
| 8 | **Optional: table values.** Needs a table-aware Research Phase step. Out of scope unless you approve a bug-fix-level change; otherwise record "tables present, values not extracted" as a missing note. | Research Phase | **needs your approval** | — |
| 9 | **Variance check.** Run the paper 3 times after the fixes, diff rule counts per pillar, and report any pillar that swings. | `scratch/test_extraction.py` loop | process | stable counts ±1 |

Tests (mocked LLM) are added per step. Docs: `docs/spec/STRATEGY_SCHEMA.md` (steps 3, 6, 7),
`docs/planning/ROADMAP_STRATEGY_ENGINEERING.md`.

---

## 4. Decisions needed from you

- **A. Completeness class.** Options: (1) keep the enum, force `partial` when core formula
  parameters are missing; (2) add a new class such as `mechanics_only`. Option 1 needs no schema change and is my recommendation.
- **B. Modification schema.** Add `parameters` (list of name/value/source) and `rationale` to
  `ModificationObject`, or keep everything in rule text? Recommend adding the two fields, optional.
- **C. Dedup policy.** Canonical pillar for the exit block: `exit` (my recommendation) vs
  `risk_management`. Same for the leverage cap: `position_sizing` vs `portfolio`.
- **D. Table values (step 8).** Approve a Research Phase table-extraction bug-fix, or accept "not extracted".

Once you pick A–D I'll implement in the order above, re-running and re-scoring after each step.
