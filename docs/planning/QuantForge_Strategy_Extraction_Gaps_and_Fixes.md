# QuantForge Strategy Extraction --- Gaps, Risks & Potential Fixes

**Context:** Strategy Phase extraction review\
**Extraction model:** GPT-4o-mini\
**Example reviewed:** *A Century of Profitable Industry Trends*\
**Strategy record:** Version 6 (draft)\
**Purpose:** Improve paper-to-strategy extraction accuracy without
redesigning the entire QuantForge pipeline.

------------------------------------------------------------------------

## 1. Executive Summary

The reviewed extraction captured the broad strategy correctly, but it is
not yet implementation-ready. The main failure pattern is not simply
that GPT-4o-mini missed rules: it also **simplified parameterized rules,
failed to connect rules distributed across sections, misclassified
existing components as absent, and appears to have invented or
misinterpreted backtest-period splits**.

GPT-4o-mini can remain the economical first-pass extraction model. The
recommended fix is to make extraction more structured and evidence-led,
with deterministic validation and targeted review---not to rely on one
model response to read, interpret, categorize, and judge a whole paper
in one pass.

## 2. Findings from the reviewed extraction

### 2.1 Entry signal: formula captured, indicator definitions omitted

**Extracted:** A long position is initiated when the close satisfies the
previous day's upper-band threshold.

**Missing or insufficiently extracted:** - What the upper band is made
from (combined Keltner and Donchian bands). - Indicator lookback periods
and parameters. - How volatility is calculated for the Keltner band. -
Exact band-combination operation. - Explicit timing details: which day's
band is compared with which day's closing price.

**Potential fix** - Make indicator definitions first-class extraction
objects, not merely text inside an entry rule. - Require a rule to
reference the indicator definition IDs it depends on. - Use a parameter
checklist for each recognized indicator (period, input series,
multiplier, smoothing, comparison, offset/lag). - Mark each missing
parameter as `not_found`, `ambiguous`, or `not_applicable`. Do not
silently fill it from common defaults.

### 2.2 Position sizing: high-level formula captured, risk budget allocation omitted

**Extracted:** Weight equals target volatility divided by asset
volatility; exposure capped at 200%, with proportional rescaling.

**Potentially missing:** - The division of the risk budget across the
number of assets/industry portfolios. - The target risk value and its
units. - The volatility lookback, estimator, and data frequency. -
Rebalancing frequency. - The meaning of the volatility value (daily vs
annualized).

**Potential fix** - Use a dedicated `position_sizing` extraction
checklist: target risk, portfolio risk budget, asset count/divisor,
volatility lookback, estimator, frequency, leverage cap,
normalization/rescaling, and rebalance frequency. - Validate units and
frequency consistency. A daily target should not be divided by
annualized volatility without an explicit conversion rule. - Store
formula and all variables/definitions separately so a formula with
undefined variables cannot be marked implementation-ready.

### 2.3 Exit: lower-band formula captured, trailing-stop behavior incomplete

**Extracted:** Exit band is the maximum of lower Donchian and Keltner
bands.

**Missing or insufficiently extracted:** - Channel periods and Keltner
parameters. - Stop initialization. - The ratchet/update rule (whether
the stop may move only upward, only downward, or both). - Trigger
condition (close below, intraday breach, etc.). - Whether a breach is
evaluated before/after updating the stop. - What happens to capital
after exit (cash, bills, another asset, or re-entry rules).

**Potential fix** - Treat a stop as a lifecycle, not a single formula:
initialization → update → breach check → action → post-exit state →
re-entry. - Require extraction of directionality (`ratchet_up_only`,
`ratchet_down_only`, `bidirectional`, `fixed`) and trigger basis
(`close`, `intraday`, etc.). - Extract the post-exit allocation behavior
separately from the exit trigger.

### 2.4 Backtest methodology: suspicious period labels

**Extracted periods:** - 2000--2015 labeled in-sample. - 2016--2020
labeled in-sample validation. - 2021--2022 labeled validation. -
2023--2024 labeled out-of-sample.

These labels do not match the century-long main historical study
described in the reviewed paper and should not be stored as formal split
rules unless the paper explicitly defines them as such.

**Potential fix** - Distinguish `study_period`,
`data_availability_period`, `in_sample`, `validation`, `walk_forward`,
`out_of_sample`, and `replication_period`. - Only assign a formal split
label when the source explicitly uses that methodology or clearly
defines it. - If the paper states a period but does not define its role,
extract it as a neutral period with `period_role: unspecified`. - Add a
validator that flags any train/validation/test classification without
direct evidence.

### 2.5 Component classification: rules exist but were marked absent

The extraction marked risk management and portfolio as absent, even
though rules were captured elsewhere under position sizing and exit. It
also marked asset selection absent, despite the paper defining a
research universe at the industry-portfolio level (not individual-stock
screening).

**Potential fix** - Classify components based on rules found across the
entire paper---not only sections routed to that component. - Support
cross-component rule links. For example, a trailing stop may be
categorized as `exit` and also linked as a `risk_control`. - Separate
the *universe definition* from *asset-selection filters*: -
`universe_definition`: which instruments/portfolios are eligible for the
study. - `asset_selection_rules`: filters or ranking rules used to
choose among the universe. - `selection_not_applicable`: if the strategy
trades a fixed universe and has no selection mechanism. - Component
status should describe whether a component is in the paper, not whether
the strategy is a complete live-trading system.

## 3. Recommended component-status model

Avoid a single binary `present / absent` status where it causes rules
found in other sections to be lost.

Suggested status values:

  -----------------------------------------------------------------------
  Status                              Meaning
  ----------------------------------- -----------------------------------
  `explicit`                          The paper states the rule directly.

  `distributed`                       Relevant rule(s) exist, but are
                                      spread across multiple sections or
                                      categorized under other headings.

  `partial`                           Some rules are present, but
                                      essential details or parameters are
                                      missing.

  `ambiguous`                         Evidence exists but cannot be
                                      confidently interpreted.

  `not_found_after_review`            A targeted review found no
                                      supporting rule in the paper.

  `not_applicable`                    The component does not logically
                                      apply to the strategy (with
                                      rationale).

  `not_reviewed`                      No adequate search/review has been
                                      performed yet.
  -----------------------------------------------------------------------

Do not treat `not_found_after_review`, `not_applicable`, and
`not_reviewed` as interchangeable.

## 4. Proposed extraction workflow changes

### Stage A --- Document map and experiment inventory

Before rule extraction, create a compact document map: - Paper sections
and subsections. - What each section appears to cover. - Every
experiment/backtest/implementation variant. - Dataset, universe,
frequency, and date range for each experiment. - Any appendix or
supplementary material.

**Output:** a `paper_map` and `experiment_inventory` with page/section
citations.

### Stage B --- Chunk-level evidence extraction

Extract atomic claims from section-sized or topic-focused chunks,
preserving: - Verbatim evidence snippet (short). - Page number and
section. - Claim type. - Extracted values and units. -
Confidence/ambiguity. - Experiment or strategy variant ID.

Do not ask the model to produce a complete strategy from a whole-paper
summary alone. Summaries can be used for navigation, but the source
chunks should support every rule.

### Stage C --- Normalize rules into a schema

Convert the atomic evidence into structured rules: - Rule statement. -
Formula. - Variables and variable definitions. - Parameters and units. -
Data inputs. - Timeframe/frequency. - Execution timing. - Rule lifecycle
(when relevant). - Strategy/experiment variant. - Provenance and
citations. - Evidence status.

Normalization must not introduce parameters absent from evidence.

### Stage D --- Cross-section component reconciliation

After extraction, run a separate pass across all extracted evidence to
identify: - Rules placed under the wrong pillar. - Components
incorrectly marked absent. - Rules that apply to multiple components. -
Contradictions between sections. - Unresolved variables or missing
implementation details.

This pass should classify evidence---not invent missing rules.

### Stage E --- Targeted verification pass

Ask the model to verify only high-risk items against source passages: -
Formula and parameter completeness. - Indicator construction. -
Entry/exit timing. - Stop behavior. - Position sizing units. - Universe
definition. - Portfolio exposure and cash handling. - Backtest date
roles. - Costs and slippage. - Conflicting statements.

The verifier should be instructed to return `supported`, `contradicted`,
`not_found_in_provided_evidence`, or `uncertain`, with a
citation/evidence snippet. `not_found_in_provided_evidence` must not be
interpreted as proof that the entire paper omits the rule unless the
relevant sections were searched.

### Stage F --- Deterministic validation

Use code for checks that do not require an LLM: - Required parameters
present for a formula. - Referenced indicator IDs exist. - Formula
variables are defined. - Units/frequency are compatible. - Periods are
valid and correctly labeled. - No unsupported formal train/test
labels. - Exposure limits and normalization math are internally
consistent. - Every extracted rule has source provenance. -
Duplicate/conflicting rule IDs and records. - Missing values use
explicit reason/status codes instead of silent nulls.

### Stage G --- Human review queue

Only send uncertain or consequential issues for human review.
Examples: - A paper uses nonstandard terminology. - A formula is
ambiguous or OCR is corrupted. - Different sections disagree. - A
parameter is stated in a figure/table but not in text. - The extraction
has a high-impact unresolved assumption.

## 5. GPT-4o-mini: recommended use

GPT-4o-mini is reasonable as a cost-conscious first pass, but the
reviewed output suggests the task is too broad when the model is asked
to extract, interpret, categorize, judge completeness, and reconstruct
backtest methodology simultaneously.

### Keep the model, narrow the jobs

Use it for: 1. Section classification and paper mapping. 2. Atomic
evidence extraction. 3. Schema normalization from cited evidence. 4.
Cross-section reconciliation. 5. Targeted verification of flagged rules.

Prefer short, bounded tasks with source passages and a strict output
schema over one large prompt.

### Add a selective stronger-model review

Do not necessarily run every paper through a more expensive model.
Escalate only: - Low-confidence or ambiguous rules. - Missing parameter
definitions. - Conflicting evidence. - High-impact
risk/exit/position-sizing rules. - Backtest methodology that appears to
be inferred rather than explicit. - Strategy records that fail
deterministic validation.

A stronger model should verify against the cited text and report
discrepancies; it should not be asked to silently rewrite the strategy.

## 6. Prompt and extraction behavior improvements

### Evidence-first instruction

Require this principle in all extraction prompts:

> Extract only claims supported by the supplied source text. Do not fill
> gaps with standard trading practice, assumed indicator defaults, or
> knowledge from other papers. If a value, rule, or parameter is not
> found in the supplied evidence, return a missing/uncertain status.
> Cite the source location for every extracted rule. Distinguish
> explicit statements from inference.

### Backtest-period instruction

> Extract each date range neutrally first. Do not label a period
> in-sample, validation, walk-forward, or out-of-sample unless the paper
> explicitly assigns that role or clearly defines the methodology.
> Preserve the author's terminology.

### Component classification instruction

> A rule may support multiple components. Search the full set of
> extracted evidence before marking a component absent. Do not equate a
> missing dedicated section with a missing strategy rule. Distinguish
> fixed-universe definition from selection filters.

### Formula instruction

> Return the formula, every parameter, each variable definition, units,
> frequency, lookback, and timing separately. A formula is incomplete if
> required variables or parameters remain undefined. Do not use
> conventional defaults to complete it.

## 7. Suggested schema additions

Consider adding fields (or equivalents in your existing schema):

``` json
{
  "status": "partial",
  "review_status": "needs_verification",
  "evidence": {
    "quote": "short source passage supporting the rule",
    "section": "Section 3.1.2",
    "page": 6
  },
  "parameters": [
    {
      "name": "lookback",
      "value": null,
      "unit": "trading_days",
      "status": "not_found_in_reviewed_evidence"
    }
  ],
  "variables": [],
  "units": null,
  "frequency": null,
  "execution_timing": null,
  "variant_id": "main_historical_test",
  "inference_level": "explicit"
}
```

These are illustrative additions, not a required schema migration. Fit
them into the existing model where possible.

## 8. Suggested acceptance checks for a strategy extraction

A strategy should not be labeled implementation-ready merely because
entry, sizing, and exit formulas exist.

### Evidence quality

-   [ ] Every rule has source location.
-   [ ] Evidence supports the exact claim.
-   [ ] Explicit vs inferred is clearly marked.
-   [ ] Missing/ambiguous information is not silently filled.

### Rule completeness

-   [ ] Indicators are defined with all required parameters.
-   [ ] Formula variables are defined.
-   [ ] Units and frequency are known.
-   [ ] Entry/exit timing is unambiguous.
-   [ ] Stop initialization/update/trigger behavior is captured where
    applicable.
-   [ ] Position-sizing inputs and constraints are defined.

### Strategy structure

-   [ ] Asset universe is defined.
-   [ ] Selection rules are distinguished from universe definition.
-   [ ] Portfolio construction is checked across the entire paper.
-   [ ] Risk rules are searched across all sections.
-   [ ] Cash or post-exit behavior is extracted if specified.

### Backtest integrity

-   [ ] Study period is extracted.
-   [ ] Experiment variants are kept separate.
-   [ ] Train/validation/test roles are evidence-backed.
-   [ ] Costs, slippage, and data limitations are recorded per
    experiment.
-   [ ] Reported metrics are tied to the correct experiment.

### Readiness

-   [ ] Unresolved high-impact items are listed.
-   [ ] Deterministic validation passes.
-   [ ] Verification pass has no unresolved contradictions.
-   [ ] Human review is completed where required.

## 9. Recommended implementation priority

### Priority 1 --- Accuracy safeguards (quick wins)

1.  Require evidence + section/page for every rule.
2.  Prohibit inferred backtest split labels without evidence.
3.  Replace binary component presence with richer status values.
4.  Make missing parameters explicit and distinguish `not_found` from
    `not_reviewed`.

### Priority 2 --- Extraction quality

5.  Extract atomic evidence before constructing strategy rules.
6.  Add formula/indicator parameter checklists.
7.  Add cross-section reconciliation.
8.  Separate experiment variants and universes.

### Priority 3 --- Validation and model routing

9.  Build deterministic strategy-schema validators.
10. Add targeted verification prompts for failed/uncertain fields.
11. Escalate high-risk/ambiguous cases to a stronger model selectively.
12. Track extraction accuracy using a small manually reviewed benchmark
    set of papers.

## 10. How to measure whether the changes work

Create a gold-standard evaluation set of papers, manually annotate: -
Entry and exit rules. - Parameters. - Sizing and risk rules. -
Universe/selection. - Portfolio construction. - Backtest periods and
experiment variants. - Evidence locations.

Then compare QuantForge outputs against the gold standard using
field-level metrics: - **Recall:** Did it find the rules? -
**Precision:** Were extracted rules actually supported? - **Parameter
accuracy:** Did it capture the right values, units, and lookbacks? -
**Classification accuracy:** Did it put rules in the right components? -
**Hallucination/unsupported-claim rate:** Did it invent methodology? -
**Evidence coverage:** Can each output be traced back to the paper?

Track these by extraction stage and model. This will show whether
GPT-4o-mini is the bottleneck or whether routing, chunking, schema,
prompts, or validation are causing the errors.

## 11. Bottom line

**Do not replace GPT-4o-mini as the first step. Fix the extraction
architecture around it first.**

The reviewed extraction shows four distinct failure classes: 1.
**Omission:** Indicator parameters and important implementation details
were missed. 2. **Misclassification:** Risk and portfolio rules were
marked absent despite being extracted elsewhere. 3. **Unsupported
interpretation:** Backtest date ranges were assigned formal split labels
without adequate evidence. 4. **Loss of context:** Different
experiments/implementations were not kept sufficiently distinct.

A practical next version of the Strategy Phase should be evidence-first,
multi-pass, cross-section aware, and validated by code. Use a stronger
model as a targeted verifier for the cases that fail checks, rather than
paying for it on every paper.

------------------------------------------------------------------------

*This document is a review and improvement proposal based on the
provided Strategy Phase extraction and the earlier comparison with the
paper. The suggested workflow/schema changes are design recommendations,
not claims that the paper itself prescribes them.*
