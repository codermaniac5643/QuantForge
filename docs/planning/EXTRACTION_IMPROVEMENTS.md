# QuantForge — Strategy Extraction Improvements

**Document:** `EXTRACTION_IMPROVEMENTS.md`  
**Based on:** `docs/planning/QuantForge_Strategy_Extraction_Gaps_and_Fixes.md`  
**Priority:** Implement fixes 1–4 before running more papers  
**Scope:** Targeted fixes only — no architectural redesign  

---

## Context

A real extraction review identified four failure classes:
1. **Omission** — indicator parameters and formula variables not captured
2. **Misclassification** — rules marked absent when present in other sections
3. **Unsupported interpretation** — backtest split labels invented without evidence
4. **Loss of context** — experiment variants not kept distinct

Fixes 1–4 below address all four with minimal code changes.
Fixes 5–7 are deferred — implement after more papers are tested.

---

## Fix 1 — Richer Component Status Enum

**Problem:** Binary `present/absent` causes rules found under one pillar to
mark another as absent even when supporting evidence exists elsewhere.

**Files to change:**
- `src/quantforge/strategy/models/enums.py`
- `src/quantforge/strategy/models/spec.py`

### `enums.py` — Add `ComponentStatus`

Replace or supplement the existing `ComponentCoverage` enum with:

```python
class ComponentStatus(str, Enum):
    """
    Richer status for a single strategy pillar.
    Replaces the binary present/absent model.
    """
    EXPLICIT = "explicit"
    # Rules exist but are spread across multiple sections or other pillars
    DISTRIBUTED = "distributed"
    # Some rules present but essential parameters missing
    PARTIAL = "partial"
    # Evidence exists but cannot be confidently interpreted
    AMBIGUOUS = "ambiguous"
    # Targeted review found no supporting rule
    NOT_FOUND_AFTER_REVIEW = "not_found_after_review"
    # Component does not logically apply to this strategy (must include rationale)
    NOT_APPLICABLE = "not_applicable"
    # No adequate search has been performed yet
    NOT_REVIEWED = "not_reviewed"
```

### `spec.py` — Update `PillarData`

Add `component_status` field alongside the existing `present` field.
Keep `present` for backwards compatibility with existing specs.

```python
class PillarData(BaseModel):
    present: bool | str = False          # keep for backwards compat
    component_status: str | None = None  # new — uses ComponentStatus values
    source_note: str | None = None
    rules: list[RuleObject] = Field(default_factory=list)
    missing_note: str | None = None
```

The extraction prompt instructs the LLM to populate `component_status`.
The writer maps it to the coverage map for display.

### Tests to write

- `test_component_status_valid_values` — all 7 values accepted
- `test_component_status_distributed_not_absent` — DISTRIBUTED pillar
  is not treated as absent in coverage map
- `test_pillar_data_backwards_compatible` — existing `present=True/False`
  still works alongside the new field

---

## Fix 2 — Evidence-First Prompt Instruction

**Problem:** LLM fills missing parameters with assumed defaults or standard
trading practice. Formula variables left undefined. Missing info silently dropped.

**File to change:**
- `src/quantforge/llm/prompts/strategy/extraction.py`

### Add to `SYSTEM_PROMPT`

Append this block to the existing system prompt:

```
EVIDENCE-FIRST RULES (mandatory):
10. Extract ONLY claims supported by the supplied source text.
11. Do NOT fill gaps with standard trading practice, assumed indicator
    defaults, or knowledge from other papers.
12. If a parameter, value, or variable is not found in the supplied
    evidence, return it with status "not_found" in a notes field.
    Do not silently omit it or use a typical default.
13. A formula is INCOMPLETE if required variables or parameters remain
    undefined. Mark the rule notes: "Formula incomplete — [variable] undefined."
14. Cite the source location (section and page) for EVERY extracted rule.
15. Indicator definitions must include: lookback period, input series,
    multiplier (if applicable), smoothing type, comparison operator,
    and offset/lag. Mark each missing parameter explicitly.
```

### Add to `build_extraction_prompt` output

Before the REQUIRED OUTPUT FORMAT block, add:

```
INDICATOR PARAMETER REQUIREMENT:
If an entry, exit, or sizing rule references an indicator (moving average,
Keltner channel, Donchian channel, ATR, RSI, etc.), you MUST extract:
- The indicator name and type
- Lookback period (or mark as not_found)
- Input series (close, high-low, etc.)
- Any multiplier or smoothing parameter
- Lag/offset (e.g. previous day's value)

Place undefined parameters in the rule's notes field:
"Parameter not found: [parameter name]"
```

### Tests to write

- `test_extraction_prompt_contains_evidence_first_instruction` — assert
  "Extract ONLY claims supported" appears in built prompt
- `test_extraction_prompt_contains_indicator_requirement` — assert
  indicator parameter block is present
- These are prompt content tests — no LLM calls needed

---

## Fix 3 — Backtest Period Extraction Rule

**Problem:** LLM assigns in-sample/validation/out-of-sample labels to date
ranges without explicit evidence from the paper. Labels are invented.

**File to change:**
- `src/quantforge/llm/prompts/strategy/extraction.py`

### Add to `PILLAR_DEFINITIONS["backtesting"]`

Replace current backtesting definition with:

```python
"backtesting": """Capture:
- Study period (start date, end date) — always extract neutrally first
- Data source and frequency
- Universe description for the backtest
- Performance metrics reported (Sharpe, CAGR, max drawdown, etc.)
- Transaction cost assumptions (or note if not stated)
- Benchmark used (or note if not stated)
- Experiment variants (if the paper tests multiple configurations)

PERIOD LABELING RULE (mandatory):
Extract each date range NEUTRALLY first.
Do NOT label a period in-sample, validation, walk-forward, or
out-of-sample unless the paper EXPLICITLY assigns that role or
clearly defines the methodology using those terms.

If the paper states a period but does not define its role,
extract it with period_role: "unspecified" and quote the author's
exact terminology in evidence.

If the paper explicitly defines train/validation/test splits,
extract those labels and cite the exact source location.

A backtest period rule with an assigned split label (in-sample,
out-of-sample, etc.) that lacks a direct evidence quote should be
flagged by the validator as "split_label_without_evidence".""",
```

### Tests to write

- `test_backtesting_prompt_contains_period_labeling_rule` — assert
  "Extract each date range NEUTRALLY" appears in built extraction prompt
- `test_backtesting_prompt_prohibits_invented_labels` — assert
  "do NOT label" instruction is present

---

## Fix 4 — Formula Completeness Check in Validator

**Problem:** Call 3 validation does not check whether formulas have
undefined variables. A formula with undefined variables passes review.

**File to change:**
- `src/quantforge/llm/prompts/strategy/validation.py`

### Add to `SYSTEM_PROMPT`

Append to validation system prompt:

```
FORMULA COMPLETENESS CHECK (mandatory):
For every rule containing a formula field:
- Verify that all variables in the formula are defined within
  the same rule or the same pillar's rules.
- If a variable appears in a formula but is not defined anywhere
  in the extracted rules, flag it as: "formula_undefined_variable"
- A formula with undefined variables must be flagged even if
  provenance is "explicit".

SPLIT LABEL CHECK (mandatory):
For every backtesting rule that assigns a split role
(in-sample, out-of-sample, validation, walk-forward):
- Verify that the evidence field contains a direct quote or
  section reference supporting that exact label.
- If no evidence supports the split label, flag it as:
  "split_label_without_evidence"
```

### Add to `build_validation_prompt` output format

Add two new fields to the required JSON output:

```json
"formula_completeness_flags": [
  {
    "pillar": "<pillar_name>",
    "rule_id": "<rule_id>",
    "undefined_variables": ["<var1>", "<var2>"],
    "issue": "formula_undefined_variable"
  }
],
"split_label_flags": [
  {
    "rule_id": "<rule_id>",
    "assigned_label": "<label>",
    "issue": "split_label_without_evidence"
  }
]
```

### Update `ValidationResult` dataclass in `validator.py`

Add two new fields:

```python
@dataclass
class ValidationResult:
    ...
    formula_completeness_flags: list[dict] = field(default_factory=list)
    split_label_flags: list[dict] = field(default_factory=list)
```

Parse them in `validate_extraction()` from the LLM response.

### Tests to write

- `test_validation_prompt_contains_formula_check` — prompt includes
  "formula_undefined_variable" instruction
- `test_validation_prompt_contains_split_label_check` — prompt includes
  "split_label_without_evidence" instruction
- `test_validation_result_has_formula_flags_field` — ValidationResult
  initializes with empty formula_completeness_flags
- `test_validation_parses_formula_flags` — mock response with formula
  flags is parsed into ValidationResult.formula_completeness_flags
- `test_validation_parses_split_label_flags` — mock response with split
  label flags is parsed correctly

---

## Deferred — Do Not Implement Now

These are correct long-term improvements but require more design work
and a gold-standard evaluation set to measure their impact.

### Fix 5 — Indicator definitions as first-class objects
Add `indicator_definitions` block per pillar. Schema addition required.
Implement after Fix 1–4 are stable and tested on 5+ papers.

### Fix 6 — Multi-pass extraction (Stages A-C)
Atomic evidence extraction before rule construction. Adds 2-3 LLM calls
per paper. Build only after recall/precision metrics show current
single-pass is the bottleneck.

### Fix 7 — Cross-section reconciliation
Post-extraction pass that checks if rules in one pillar logically support
another. Requires a reconciliation call. Build after Fix 1–4.

---

## Implementation Order

1. Fix 1 (enum + schema) — no LLM dependency, test first
2. Fix 2 (evidence-first prompt) — prompt change, test with mock
3. Fix 3 (backtest period rule) — prompt change, test with mock
4. Fix 4 (validator flags) — dataclass + prompt + parse, test with mock
5. Run test suite — all existing tests must still pass
6. Run live extraction on 2–3 papers to verify improvement

---

## Acceptance Criteria

- All existing tests pass (782+ currently)
- New tests pass (target: ~15 new tests across 4 fixes)
- Live extraction on the AMD paper produces no invented split labels
- Live extraction flags undefined formula variables where present
- Component status shows DISTRIBUTED or PARTIAL instead of absent
  for pillars where supporting rules exist in other sections

---

## Notes for Agent

- Read `docs/spec/STRATEGY_SCHEMA.md` sections 7 and 9 before implementing
- Read `src/quantforge/strategy/models/spec.py` fully before touching it
- Keep `PillarData.present` field — do not remove it, existing specs depend on it
- Keep `ComponentCoverage` enum — `ComponentStatus` is additive, not a replacement
- Do not change `StrategySpecification.component_coverage` type — keep as `ComponentCoverageMap`
- Mock all LLM calls in tests — no real API calls
- Run `pytest` after each fix, not just at the end
