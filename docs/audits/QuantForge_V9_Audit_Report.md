# QuantForge — Version 9 Strategy Extraction Audit

**Paper:** *A Century of Profitable Industry Trends* — Carlo Zarattini & Gary Antonacci  
**Paper ID:** `8784b5a1-38ee-4833-a234-1819388e82e8`  
**Strategy ID:** `c8228a51-fa5a-489e-8d90-0156d500b550`  
**Reviewed artifact:** `review_paper9.md` / strategy `spec_v9.json`  
**Review date:** 2026-11-28


## Executive summary

Version 9 is a meaningful improvement in auditability: provenance is present, inferred rules have evidence, missing pillars are recorded, and the extraction audit exposes which sections were used/skipped. However, the strategy is still **not source-faithful or backtest-ready**.

The largest remaining defects are:

1. **Rules are mapped to the wrong pillar.** Portfolio leverage, volatility targeting, and proportional scaling are filed under Market Eligibility; Position Sizing and Portfolio are marked present but have no extracted rules.
2. **Known parameters are marked missing even though the paper explicitly provides them.** Entry and exit band settings, the volatility target, the volatility lookback, and the portfolio rebalance cadence are available in the source.
3. **The exit lifecycle is not complete.** The lower-band and ratcheting stop formulas are extracted, but the actual close/stop-hit condition and cash/re-entry behavior are not represented.
4. **Backtest periods appear unsupported and conflict with the source study periods.** The V9 review sheet lists 2000–2015, 2016–2020, 2021–2022, and 2023–2024. The paper's main historical test runs July 1926–March 2024; its ETF dataset runs January 2005–March 2024. Do not attribute V9's train/validation splits to the paper unless another source passage explicitly supports them.
5. **Audit coverage is incomplete.** Only sections `[0, 2, 3, 4, 13]` were used; `[1, 12, 14, 15]` skipped; `[5–11]` filtered as too short. The paper's key sizing/exit and empirical sections are concentrated in passages that need complete coverage and cross-section reconciliation.
6. **The review/validation step did not complete.** The methodology is `research_only`, `suitable_for_backtest=false`, and assessment was not performed due to a failed/skipped validation call or budget exhaustion. This status is honest, but it should not prevent deterministic completeness and source-fidelity checks from running.

**Recommended direction:** keep GPT-4o-mini for the first pass for now. Make the pipeline evidence-first and multi-pass, with section coverage, structured rule routing, source-aware reconciliation, and deterministic checks before spending tokens on LLM assessment.

---

## 1. Findings: errors, evidence, and pipeline fixes


### P0 — Rules are routed to the wrong pillars

**V9 evidence:** `eligibility_1`, `eligibility_2`, and `eligibility_3` contain the 200% gross exposure cap, volatility sizing, and proportional rescaling. `position_sizing` is marked present but has no rules. `portfolio` is marked present but has no rules.

**Paper evidence:** Section 3.2 explicitly describes volatility sizing, equal risk contribution intent, the 1.5%/N target, 14-day return volatility, 200% exposure cap, proportional rescaling, and daily rebalancing. This is Position Sizing and Portfolio/Exposure Management—not market eligibility. See paper PDF pp. 7–9 (lines around 207–266).

**Pipeline change:**
- Add a canonical rule-to-pillar mapping table (or enum-backed classifier) for each rule family.
- Extract candidate rules into a neutral `rule_candidates` list first; do not assign pillar during first extraction.
- Route each candidate by rule semantics and supporting section heading, then reconcile against the source structure.
- Treat `market_eligibility` as entry gating/universe eligibility only. Gross leverage, weights, volatility targets, rebalance mechanics, and cash deployment belong to sizing/portfolio/risk.
- If two pillars are plausible, preserve a primary pillar plus explicit cross-reference rather than duplicating or misclassifying silently.

**Acceptance test:** a paper containing the exact 200% leverage/volatility-sizing statements must populate position-sizing and portfolio/exposure fields; `market_eligibility` must not contain those rules.


### P0 — Source-present parameters are reported as missing

**V9 evidence:** Entry notes say the upper-band indicator/lookback/input/multiplier/smoothing are missing. Exit notes similarly report missing `n`, `k`, and price input. But the paper defines these values and formulas.

**Paper evidence (source values):**
- Keltner upper band: `n=20`, `k=2`; close-only adapted width uses `1.4 × k × average absolute daily price change` over n observations.
- Keltner lower band: `n=40`, `k=2`, with the same close-only width adaptation.
- Donchian upper lookback: 20 days.
- Donchian lower lookback: 40 days.
- Upper combined band: `min(DonchianUp(20), KeltnerUp(20,2))`.
- Lower combined band: `max(DonchianDown(40), KeltnerDown(40,2))`.
- Entry: `Price_t >= UpperBand_{t-1}`.

See paper PDF pp. 5–7, Section 3.1, equations (3)–(7), and p. 7 for the Donchian lookbacks.

**Pipeline change:**
- Add a `parameter reconciliation` pass after formula extraction.
- For every formula, create a required-parameter checklist derived from formula/indicator type (e.g., lookback, source series, smoothing, multiplier, calculation convention).
- Search source passages around indicator definitions, including adjacent paragraphs and equation captions, rather than relying only on the chunk where the formula was first found.
- Reconcile every `missing_parameter` against the full paper evidence index. A parameter may only remain missing after a targeted search with reviewed passages recorded.
- Keep source terminology and formula notation in the extracted evidence; normalized values should be separate fields.

**Acceptance test:** V9-style extraction cannot leave `n=20`, `k=2`, Donchian 20/40, or the close-only 1.4 adjustment as missing when these are present in the source sections.


### P0 — Position sizing formula is incomplete

**V9 evidence:** Volatility weight is recorded as `TargetVol / sigma`, but `TargetVol` is undefined; volatility is described as 14-day, with input/method/smoothing flagged missing. The formula appears under Eligibility.

**Paper evidence:** Per-position target is `1.5% / N`; `sigma_j,t` is 14-day volatility of asset j returns. The intended weight is inversely proportional to that volatility. When summed gross exposure is at least 200%, weights are rescaled proportionally to the 200% cap. Weights are rebalanced daily using the end-of-day optimal weights. See pp. 7–9, Section 3.2, equations (8)–(10).

**Pipeline change:**
- Parse formulas into expression + variable definitions + units + window + data series + frequency.
- Extract formula definitions and nearby explanatory prose together.
- Add a formula-completeness validator: every variable must be defined or explicitly marked unresolved; every rolling window must have a value; every measurement must specify the series/return-vs-price basis where the source states it.
- Add a pillar check that `position_sizing` cannot be `present` with an empty rules array if sizing is explicit in the paper.

**Acceptance test:** weight formula contains `1.5%/N`, 14-day return volatility, and the 200% cap/rescaling; the rule is placed under Position Sizing/Portfolio Management, not Eligibility.


### P0 — Stop mechanism extracted, stop-trigger action missing

**V9 evidence:** Lower-band formula and stop ratchet are present. The review sheet states that the closing condition is truncated/missing and risk/exit are partial.

**Paper evidence:** The trailing stop is the maximum of the prior trailing stop and the lower band, so it never moves downward. A long position is maintained while close does not cross the stop; the position is stopped out when the stop is hit. The example also shows a new long entry after the trend re-establishes. See pp. 9–11, Section 3.2.1 and Section 3.3.

**Pipeline change:**
- Extract trade lifecycle actions (open, maintain, update stop, close, cash allocation, re-entry) separately from indicator formulas.
- For each stop-loss/trailing-stop rule, require a trigger condition and an action field (e.g., `close_position_on_close_cross`), not merely the stop update equation.
- Section 4/graphical example must be included as evidence during exit reconciliation; do not assume Section 3's equation alone is the complete exit rule.
- Avoid marking exit partial solely because no profit target exists: if the source uses stop-based exits and explicitly has no profit target, mark profit target `not_stated` rather than treating it as a missing required component.

**Acceptance test:** Exit extraction includes the lower-band calculation, upward-only ratchet, stop-hit close action, and source-supported re-entry behavior, with no invented fixed profit target.


### P0 — Backtest date splits are likely fabricated or misattributed

**V9 evidence:** Review sheet says 2000–2015 in-sample, 2016–2020 in-sample validation, 2021–2022 validation, and 2023–2024 out-of-sample, with attribution to Section 2.2.

**Paper evidence:** Section 2.1 states daily 48-industry total returns from July 1926 to March 2024. The ETF dataset covers January 2005 to March 2024. Section 4 evaluates the century-long strategy. These split labels do not match the periods described in the source.

**Pipeline change:**
- Require period evidence to include a verbatim date span plus source locator.
- Add a temporal-consistency check comparing extracted periods to dataset coverage, experiment scope, and section context.
- Never synthesize train/validation/test splits from a backtest timeframe. If a split is not explicitly described, record `split_design: not_stated`.
- Use separate experiment IDs/scopes for the century-long industry test and the ETF test; do not merge their datasets, cost assumptions, or metrics.

**Acceptance test:** the base paper spec reports the main dataset period July 1926–March 2024 and ETF dataset period January 2005–March 2024; the four V9 split dates are not accepted as paper-defined splits without evidence.


### P1 — Portfolio pillar is empty despite explicit portfolio behavior

**V9 evidence:** `portfolio` is marked present with no rules. Missing note claims rebalancing frequency and cash allocation are not stated.

**Paper evidence:** positions are rebalanced daily. When no industry is in an uptrend, exposure to that asset is zero and available cash is invested in 1-month Treasury bills. When leverage is used, borrowing cost is the 1-month T-bill rate. See pp. 8–9 and 11–12, Sections 3.2 and 4.

**Pipeline change:**
- Add portfolio-management extraction targets: rebalance frequency, gross/net exposure, cash fallback, cash instrument, borrow/financing assumption, long/short constraint, and portfolio aggregation.
- Add a `not_stated` vs `not_found_after_review` distinction. A statement should not be labeled absent until relevant sections and experiment descriptions are reviewed.
- Reconcile portfolio rules against both strategy description and empirical implementation assumptions.

**Acceptance test:** Portfolio pillar contains daily rebalance, T-bill cash allocation when trends are absent, and T-bill financing assumption when leveraged; fields unsupported by the paper remain explicitly not stated.


### P1 — Backtest evidence is mixed across experiments and missing costs/benchmark context

**V9 evidence:** Backtesting extraction has the data/universe and reported return/Sharpe, but missing note says costs and a specific benchmark are not stated.

**Paper evidence:** The main 100-year industry test explicitly excludes commissions and slippage and compares against the US market. The ETF section is a separate experiment that studies transaction costs/slippage. The main dataset is 48 industry portfolios; the ETF dataset is 31 State Street sector ETFs.

**Pipeline change:**
- Model backtest findings by `experiment` rather than a single flat backtest pillar.
- Each experiment must carry dataset/universe, dates, benchmark, cost assumptions, metrics, and methodology variants.
- Cost/benchmark missingness must be scoped per experiment. Do not apply ETF transaction-cost findings to the 100-year test or say costs are wholly absent from the paper.
- Require metric provenance to include experiment and table/figure locator.

**Acceptance test:** century experiment: 48 industries, July 1926–March 2024, US-market comparison, no commissions/slippage. ETF experiment: 31 State Street ETFs, January 2005–March 2024, cost/slippage analysis. Metrics cannot be cross-assigned between scopes.


### P1 — Missing-component/completeness classification is inconsistent

**V9 evidence:** `research_only` is shown as the completeness class even though many rules exist; checklist item 5 fails. `position_sizing` and `portfolio` are labeled present but contain zero rules, while Eligibility is overloaded.

**Pipeline change:**
- Calculate pillar status from validated rule counts and required-field coverage, not from the LLM's free-form classification.
- Define statuses: `present` (evidence-backed rules cover the pillar's core required items), `partial` (some but not all core items), `absent` (reviewed source has no relevant rule), `not_reviewed` (coverage incomplete), and `not_applicable` (only when justified by strategy type).
- Compute overall completeness from pillar statuses; keep implementability (`research_only`, `backtest_ready`, etc.) as a separate dimension.
- A pillar marked `present` must have at least one validated rule or an explicit rationale for a non-rule configuration.

**Acceptance test:** zero-rule pillars cannot be labeled `present` by default; incomplete section coverage forces `not_reviewed` instead of a confident absence.


### P1 — Section coverage / chunk selection is not reliable enough

**V9 audit evidence:** Sections used `[0, 2, 3, 4, 13]`; skipped `[1, 12, 14, 15]`; sections 5–11 filtered as too short. Yet the core methodology and empirical results are spread across sections and adjacent text; the extraction misses or misattributes key details.

**Pipeline change:**
- Create a paper-level section inventory (headings, page range, length, tables/equations/figures) before extraction.
- Replace the short-chunk filter with a context-aware threshold: short chunks containing equations, parameter tables, references, or lifecycle statements must not be discarded.
- Track per-section/per-pillar coverage and expose the reason each section was skipped (duplicate, irrelevant, no text, too short after cleaning, budget deferral).
- Add mandatory coverage rules: indicator definitions/parameters, sizing, exits/stop actions, portfolio/cash behavior, backtest setup/results, limitations/costs.
- If budget is constrained, prioritize coverage of strategy-defining sections over arbitrary chunk order and mark deferred sections `not_reviewed`.

**Acceptance test:** audit output makes it impossible to silently omit a source section; all mandatory topics have reviewed evidence or an explicit `not_reviewed` reason.


### P2 — Validation failure should not erase deterministic review

**V9 evidence:** Methodology assessment strength/weakness are not assessed because the validator call failed or was skipped due to budget exhaustion. The spec remains `research_only` and unsuitable for backtesting.

**Pipeline change:**
- Separate LLM assessment from deterministic validation.
- Run inexpensive checks first: provenance schema, formula variables, required parameter completeness, pillar routing, dates, entry/exit lifecycle, experiment scoping, and missing-component consistency.
- Report validation state as `completed`, `failed`, or `budget_skipped` with structured error details.
- If the LLM reviewer fails, preserve extracted evidence and run deterministic checks; never imply review was completed.
- Add retry/queue behavior only for assessment, not the full extraction, to avoid re-spending tokens.

**Acceptance test:** budget exhaustion still yields a useful deterministic audit with precise failed checks, and the assessment status is explicitly `not_assessed_budget_skipped`.


## 2. Proposed pipeline architecture


```text
PDF / parsed paper
    ↓
1. Document inventory
   - pages, headings, sections, tables, equations, figure captions
   - section coverage ledger
    ↓
2. Experiment map (paper-level)
   - experiment names and scope
   - universes, dates, data sources, benchmarks, costs
    ↓
3. Evidence extraction (section-aware, multi-pass)
   A. indicator/formula definitions + parameters
   B. entry conditions
   C. sizing and position management
   D. risk/stop mechanics + trade lifecycle
   E. portfolio behavior + cash/financing
   F. backtest methodology + results + limitations
    ↓
4. Neutral rule candidates
   - raw evidence excerpt
   - source locator
   - formula/variables/parameters
   - confidence/evidence type
   - lifecycle action where relevant
    ↓
5. Rule normalization & pillar routing
   - deterministic mapping first
   - LLM only for ambiguous routing
    ↓
6. Source reconciliation
   - check every required formula parameter
   - search full paper evidence index for missing fields
   - check conflicting / repeated statements
    ↓
7. Deterministic validation
   - formula completeness
   - date consistency
   - pillar/rule consistency
   - experiment scope
   - lifecycle completeness
   - coverage completeness
    ↓
8. Completeness & implementability assessment
   - calculated coverage state
   - separate implementation-readiness state
   - LLM qualitative assessment only if evidence is complete
    ↓
9. Review sheet + immutable evidence ledger
```


## 3. Suggested status semantics

| Status | Use when |
|---|---|
| `present` | Pillar's core requirements are covered by source-backed, validated rules. |
| `partial` | Some source-backed rules exist, but one or more core requirements remain unresolved. |
| `absent` | Relevant source sections were reviewed and no rule is described. |
| `not_reviewed` | Coverage is incomplete, sections were skipped, or budget prevented review. |
| `not_applicable` | Pillar does not apply to this strategy; rationale required. |
| `not_stated` | A specific field (e.g., profit target) is not described in the source after review. |
| `not_found_after_review` | Targeted evidence search was completed but no source passage was found; include search scope. |

Do not conflate these states. In particular, `not_reviewed` is not `absent`, `not_stated` is not a missing extraction bug, and `research_only` is not a coverage class.


## 4. Prioritized implementation plan


### Phase 1 — Stop high-impact errors (P0)
1. Neutral rule candidate extraction before pillar assignment.
2. Deterministic rule-family-to-pillar routing.
3. Formula + variable + parameter reconciliation against the evidence index.
4. Lifecycle extraction: entry → position → stop update → close → cash → re-entry.
5. Source-supported experiment dates and date consistency validator.

### Phase 2 — Coverage and quality (P1)
6. Paper inventory and section coverage ledger.
7. Context-aware short-section filtering.
8. Experiment-scoped backtest schema (data, dates, benchmark, costs, metrics).
9. Completeness calculated from validated pillar evidence, not LLM output.

### Phase 3 — Resilience and efficiency (P2)
10. Deterministic review even if LLM assessment fails.
11. Retry only assessment/ambiguous items.
12. Track per-field source evidence and confidence; measure parameter recall and unsupported-claim rate on a small benchmark set.


## 5. Benchmark/acceptance checklist for this paper

- [ ] 48-industry dataset scope captured; NYSE/AMEX/NASDAQ stocks grouped by prior-year 4-digit SIC and annual market-cap weighting.
- [ ] Industry daily total-return dataset period captured: July 1926–March 2024.
- [ ] Separate 31-ETF experiment captured: January 2005–March 2024.
- [ ] Keltner upper: 20 days, k=2, close-only adaptation factor 1.4.
- [ ] Keltner lower: 40 days, k=2, close-only adaptation factor 1.4.
- [ ] Donchian upper: 20 days; Donchian lower: 40 days.
- [ ] Upper band = minimum of Donchian upper and Keltner upper.
- [ ] Entry uses close t versus upper band t−1; long-only.
- [ ] Per-asset volatility target `1.5% / N`; 14-day volatility of returns.
- [ ] Gross exposure cap 200% and proportional rescaling formula captured.
- [ ] Daily rebalance captured.
- [ ] Lower band = maximum of 40-day Donchian lower and 40-day Keltner lower.
- [ ] Trailing stop is upward-only; update with max(previous stop, lower band).
- [ ] Stop-cross close action and re-entry after trend re-establishment captured.
- [ ] Cash fallback = 1-month Treasury bills when no trend; leverage financing rate = 1-month T-bill rate.
- [ ] Main historical test explicitly marked as excluding commissions/slippage; benchmark is US market.
- [ ] ETF experiment's transaction-cost/slippage analysis stays scoped to that experiment.
- [ ] V9 date splits (2000–2015 etc.) are not accepted as paper facts unless independently evidenced.
- [ ] Any unreviewed sections/fields remain `not_reviewed`, not `absent`.


## 6. What should be improved in the next version

Do not spend the next iteration primarily on changing the LLM model or rewriting prompts. The review sheet demonstrates that V9 can find and paraphrase many explicit rules; the recurring failure pattern is **retrieval coverage, source-context reconciliation, field routing, and deterministic consistency checks**.

The next version should aim to make the extraction auditable and correct before increasing model complexity:

- Evidence first, normalized schema second.
- Every rule carries exact source locator and evidence excerpt.
- Every formula has a parameter checklist.
- Pillar status is calculated, not guessed.
- Experiment/backtest data is scoped and independently validated.
- Missing data is typed as not stated, not found after review, or not reviewed.
- Budget failures never silently reduce source coverage.

**Suggested V10 goal:** pass the benchmark checklist above and produce a deterministic review report that pinpoints each remaining issue without depending on an LLM validation call.

---

## Source references

- Paper PDF: https://concretumgroup.com/wp-content/uploads/2026/02/A-Century-of-Profitable-Industry-Trends.pdf
- SSRN paper: https://papers.ssrn.com/sol3/papers.cfm?abstract_id=4857230
- Concretum overview: https://concretumgroup.com/a-century-of-profitable-industry-trends/
- User's V9 review sheet: `review_paper9.md`

Paper locations used in this audit: Section 2.1 (dataset/universe), pp. 2–4; Section 3.1 and equations (3)–(7), pp. 5–7; Section 3.2 and equations (8)–(10), pp. 7–9; exit criteria and trailing-stop equations, pp. 9–10; graphical stop/maintenance/re-entry example, pp. 10–11; empirical results/cost assumptions, pp. 11–13; ETF experiment, later sections of the paper.
