# Ground Truth — arXiv 2412.14361 (paper `8784b5a1-38ee-4833-a234-1819388e82e8`)

**Purpose:** Manual inventory of everything the paper contains, used to score each extraction iteration
(`python3 scratch/test_extraction.py`). Every item has an ID (`G-xx`). Each iteration marks each ID
✅ captured / ⚠️ partial or wrong / ❌ missing. Fix code for ❌/⚠️, rerun, rescore.

Source of truth: `research_library/<id>/text.txt` (pdf → text), page numbers are PDF page numbers.

---

## 0. Paper identity (data issue, not an extraction issue)

| Field | In DB / metadata.json | Actual PDF |
|---|---|---|
| Title | A Century of Profitable Industry Trends | **Refining and Robust Backtesting of A Century of Profitable Industry Trends** |
| Authors | Zarattini, Antonacci | Massaad, Moawad, Fares, Vairungroj (Columbia, mentor N. Cohen) |
| Abstract | "Entry, exit, and position sizing rules are explicitly defined" | Revisits the original strategy; modifications + WFA; concludes results do not generalize |

arXiv 2412.14361 is the **Columbia companion/refinement paper**. The original Zarattini & Antonacci paper is
SSRN 4857230 (this paper's ref [1]). Consequences:
- The PDF contains only a **summary** of the original strategy (Sec. 3, equations 1–12) — `n`, `k`, `TargetVol`
  values are genuinely **not stated** anywhere. Flagging them as missing is correct.
- The paper's own content is the **modifications** (Sec. 4) and their poor out-of-sample results.
- The DB abstract was hand-written and does not match the PDF. The screener reads this abstract.

---

## 1. Structure of the paper

| Sec | Title | Page | Content type |
|---|---|---|---|
| Abs | Abstract | 1 | summary |
| 1 | Introduction | 1–2 | motivation |
| 2 | Data (2.1 sources, 2.2 periods, 2.3 PIT, 2.4 preprocessing) | 2–3 | backtesting |
| 3 | Original Strategy Overview (3.1.1 entry, 3.1.2 sizing, 3.1.3 exit, 3.2 improvements) | 3–5 | entry/sizing/exit/portfolio |
| 4 | Suggested Modifications (4.1–4.7) | 5–7 | new rules (variants) |
| 5 | Results (Tables 1,3,4,5; Figs 1–6) | 7–11 | metrics |
| 6 | Discussion (6.1–6.7) | 11–13 | conclusions |
| 7 | Summary | 13 | conclusions |

`sections.json` segmentation (16 entries) is wrong: headings like "A long position is initiated when…" and
"A position is closed if:" are equation lines, not headings. Section idx 4 ("A position is closed if:", 9,210 chars)
contains **3.1.3 exit → 3.2 → all of Sec. 4 → start of Sec. 5**. Idx 5–11 are table fragments (<200 chars).

---

## 2. Ground-truth checklist

### A. Original strategy (Sec. 3) — base spec content

| ID | Item | Pillar | Page |
|---|---|---|---|
| G-01 | Long-only trend following on 48 US industry portfolios | asset_selection | 1,3 |
| G-02 | UpperBand = min(DonchianUp, KeltnerUp) per asset j, day t (eq 1) | entry | 3 |
| G-03 | KeltnerUp = EMA(P,n) + 1.4·k·(1/n)Σ\|ΔP\| (eq 2) | entry | 4 |
| G-04 | DonchianUp = max(P_t … P_{t-n+1}) (eq 3) | entry | 4 |
| G-05 | Entry: long when P_t,j ≥ UpperBand_{t-1,j} (eq 4) | entry | 4 |
| G-06 | Vol-scaling weight ω = TargetVol / σ_j,t (eq 5) | position_sizing | 4 |
| G-07 | σ = 14-day rolling volatility | position_sizing | 4 |
| G-08 | Max leverage: Σω ≤ 200% (eq 6) | position_sizing / risk | 4 |
| G-09 | Rescale proportionally if violated: ω* = ω/Exposure · 200% (eq 7) | position_sizing | 4 |
| G-10 | LowerBand = max(DonchianDown, KeltnerDown) (eq 8) | exit | 4 |
| G-11 | KeltnerDown = EMA(P,n) − 1.4·k·(1/n)Σ\|ΔP\| (eq 9) | exit | 4 |
| G-12 | DonchianDown = min(P_t … P_{t-n+1}) (eq 10) | exit | 4 |
| G-13 | TrailingStop_{t+1} = max(TrailingStop_t, LowerBand_t) (eq 11) | exit | 4 |
| G-14 | Exit when P_t,j ≤ TrailingStop_t,j (eq 12) | exit | 4 |
| G-15 | **Uninvested cash allocated to 1-month T-bills** (47% of days / 4,276 days since 2000) | portfolio | 5 |
| G-16 | Parameters n, k, TargetVol are NOT specified in this paper (must be recorded as missing) | gap | 5 |
| G-17 | Original headline: 18.2% annualized, Sharpe 1.39 vs market 9.7% / 0.63 (cited from [1]) | backtesting | 1 |

### B. Data & backtest protocol (Sec. 2)

| ID | Item | Page |
|---|---|---|
| G-20 | Source: Kenneth French 48 Industry Portfolios (daily, total returns) | 2 |
| G-21 | Source: Fama-French daily research factors (market return, T-bill rate) | 2 |
| G-22 | Portfolios rebalanced annually by market cap; stocks assigned by prior-year 4-digit SIC; NYSE/AMEX/NASDAQ; removed at CRSP delisting | 2 |
| G-23 | Data period stated as 2000–2024 (note: original is 1926–2024) | 2 |
| G-24 | Split: In-sample 2000–2015 (train/optimize) | 2 |
| G-25 | Split: In-sample Validation 2016–2020 | 2 |
| G-26 | Split: Validation 2021–2022 | 2 |
| G-27 | Split: Out-of-sample 2023–2024 | 2 |
| G-28 | PIT: signals lagged `.shift(1)` | 3 |
| G-29 | PIT: portfolio weights lagged `.shift(1).fillna(0)` | 3 |
| G-30 | PIT: returns `pct_change(fill_method=None).fillna(0)` | 3 |
| G-31 | Preprocessing: `pd.to_numeric(errors='coerce')`; returns < −99% → NaN | 3 |
| G-32 | Drop rows with missing mkt_ret / tbill_ret | 3 |
| G-33 | Transaction costs NOT stated (must be recorded as missing) | — |

### C. Modifications (Sec. 4) — these are variants / new rules, the bulk of the paper

| ID | Item | Page |
|---|---|---|
| G-40 | 4.1 Fallback: keep all capital invested, no T-bills; original had 50 all-zero-signal days since 2000 | 5 |
| G-41 | Fallback 1 (moving-average): short/long MA ratio of asset returns, pick highest; second tier equal-weight if still all-zero | 5 |
| G-42 | Fallback 1 grid: MA window 20–100, UP_DAY 5–20, DOWN_DAY 15–40 | 5 |
| G-43 | Fallback 2 (risk-parity): inverse-vol normalised weights on all-zero days; equal-weight if vol unavailable | 5 |
| G-44 | Fallback 3 (equal-weight) baseline | 5 |
| G-45 | 4.2 Momentum signal: avg return over MOMENTUM_WINDOW, **top 10 industries**, then inverse-vol weighting; all-zero days drop 50 → 2; equal-weight on those 2 | 5–6 |
| G-46 | MOMENTUM_WINDOW tested: 20 / 60 / 360 days | 8 |
| G-47 | 4.3 Optimise rolling period (Donchian/Keltner) and target-vol on in-sample; metrics Sharpe, IRR | 6 |
| G-48 | 4.4 Equal-weight allocation replacing risk-parity (rationale: vol estimates unstable) | 6 |
| G-49 | 4.5 Leftover capital → S&P 500 index instead of T-bills; CRSP dsp500list membership, dsf returns, market-cap weighted | 6 |
| G-50 | 4.6 Industry exclusion: composite score of standardised Sharpe, IRR, hit ratio, max drawdown, alpha; ranked on in-sample, tested on in-sample validation; rankings from prior period | 7 |
| G-51 | 4.7 Walk-forward: 5y train, 1y test, shift 1y; grid search over UP_DAY, DOWN_DAY, ADR_VOL_ADJ, KELT_MULT, target_vol | 7 |
| G-52 | WFA fixed params: AUM0 = 1, max leverage 2.0, optional cash-flow reinvestment | 7 |
| G-53 | Sharpe formula: SR = E[r−rf]/σ(r−rf)·√252 (eq 13); primary optimisation metric; parallelised | 7 |

### D. Results (Sec. 5–7)

| ID | Item | Page |
|---|---|---|
| G-60 | Table 1 (MA fallback): Alpha/Beta/Worst/Best day for UP5/DOWN15 and UP20/DOWN40, ma 20 & 100, across is/isv/v/pt1 | 7–8 |
| G-61 | Table 3 (risk-parity fallback) metrics | 8 |
| G-62 | Table 4 (equal-weight fallback) metrics | 8 |
| G-63 | Table 5 (momentum MW 20/60/360) Alpha/Beta/Worst/Best returns | 8–9 |
| G-64 | Figures 1–6 exist (opt, equal-weight, S&P, top-k Sharpe, exclusion, WFA vs market) — images, no numbers | 9–11 |
| G-65 | Conclusion: MA fallback best fallback; momentum improved returns but failed on pt1 (live); all modifications overfit and failed to generalise; WFA underperformed market (sector correlation, efficiency) | 11–13 |
| G-66 | Overall assessment: not implementable as a profitable strategy as-is; useful as a negative/robustness result | 13 |

---

## 3. Expected spec shape (what a correct extraction should look like)

- **Base spec:** only Sec. 3 original strategy + Sec. 2 protocol. Missing: parameter values (n, k, TargetVol), transaction costs, regime, eligibility.
- **Sec. 4 content** is explicitly paper-stated *modifications*. Not `quantforge_added`; they must either be captured as
  `explicit` rules labelled as paper variants (needs a schema decision) or listed in a `modifications` / notes structure.
  Silently dropping them is the current failure.
- **Portfolio pillar** is `present` (T-bill cash allocation, G-15; fallback rules) — extraction marked it absent.
- **Completeness:** `partial` is defensible (core parameters not given); `complete_strategy` overstates.
- **Assessment:** weakness must mention the paper's own finding that results do not generalise.

---

## 4. Iteration log

### Iteration 0 — baseline (`strategy_spec.json`, 2026-12-01, 18,674 in / 5,429 out tokens)

Saved as `scratch/iterations/iter0_strategy_spec.json`.

| ID | Status | Note |
|---|---|---|
| G-01 | ✅ | asset_selection_1 |
| G-02 | ⚠️ | in asset_selection_6 (wrong pillar, leakage flagged) not entry; formula present |
| G-03 | ❌ | KeltnerUp formula never extracted |
| G-04 | ❌ | DonchianUp formula never extracted |
| G-05 | ✅ | entry_1 (but notes claim "UpperBand definition not found" although eq 1 exists — cross-rule reconciliation missing) |
| G-06 | ✅ | sizing_1 (note says "TargetVol not found" — correct, but "smoothing = rolling volatility" is invented) |
| G-07 | ✅ | sizing_2 |
| G-08 | ✅ | sizing_3 / risk_2 (duplicated across pillars) |
| G-09 | ✅ | sizing_4 / risk_3 (duplicated) |
| G-10 | ✅ | exit_1 |
| G-11 | ✅ | exit_2 |
| G-12 | ✅ | exit_3 |
| G-13 | ✅ | exit_4 (also duplicated in sizing_5, risk_4 — leakage) |
| G-14 | ❌ | exit condition P ≤ TrailingStop (eq 12) missing |
| G-15 | ❌ | T-bill cash allocation missing; portfolio marked absent |
| G-16 | ⚠️ | only as per-rule "Parameter not found" notes; no top-level missing-parameter record |
| G-17 | ⚠️ | only in bt_10 vaguely; numbers absent |
| G-20–G-22 | ✅/⚠️ | bt_1, bt_2, asset_selection_2–4 (universe details duplicated) |
| G-23 | ⚠️ | "2000 to 2024" present but contradiction with 1926–2024 not noted |
| G-24–G-27 | ✅ | bt_3–bt_7 captured **but** tagged `split_label_requires_verification` by guard 3 — false positive, labels are verbatim in paper |
| G-28–G-30 | ⚠️ | merged into one rule bt_8 |
| G-31 | ❌ | −99% / to_numeric rule missing |
| G-32 | ✅ | bt_9 |
| G-33 | ✅ | missing_note on backtesting |
| G-40–G-53 | ❌ | **entire Sec. 4 missing** (all fallbacks, momentum, optimisation, S&P alloc, exclusion, WFA, Sharpe formula) |
| G-60–G-63 | ❌ | no result tables (sections filtered as <200 chars; tables.json fragments useless) |
| G-64 | ❌ | |
| G-65 | ❌ | Sec. 6/7 conclusions not reflected in assessment |
| G-66 | ⚠️ | assessment says "broadly testable", opposite of paper's conclusion |

Other defects: wrong `source_ref` ("Section 12, p.8", "Section 0"), wrong page numbers (sizing "p.5" is p.4),
`portfolio`/`market_*` absent with generic missing_notes, completeness `complete_strategy`.

**Score: ~19 / 45 captured; all of Sec. 4–7 missing.**

Suspected root causes (to verify in code, in order):
1. `sections.json` segmentation merges Sec. 3.2–5 into idx 4; routing/extraction sees one 9k-char blob labelled with an equation line.
2. Sections 5–11 (table fragments) filtered for length; results content lost.
3. Extraction prompt has no home for "modifications/variants described by the paper".
4. Guard 3 false-positives on verbatim date splits.
5. Source refs generated from section index, not real section numbers/pages.

### Iterations 1–6 (after segmentation fix + modifications block)

Snapshots: `scratch/iterations/iter1..iter6_strategy_spec.json`. Cost ≈ $0.01 per run (~28k in / 10k out).

| Iter | Change made | Result |
|---|---|---|
| 1 | Strategy-side re-segmentation from `text.txt` (`segmenter.py`); `modifications` block; Call 2 modifications step | 30 sections (was 16 broken). Sec 3–7 now reach the LLM. All 6 modifications dropped (model omitted modification-level `source_ref`); Sec 4 leaked into base pillars; 19 guard-2 flags |
| 2 | `source_ref` derived from rule refs; guard 2 treats formula LHS as definitions + ignores flattened subscripts (`Pt`); "base strategy only" prompt rule | 6/7 modifications; mod_5 dropped (list-valued `data_inputs`); Sec 4 still leaking into asset_selection |
| 3 | `RuleObject` joins list text fields; guard 2 definitions across pillars; chapter-level exclusion of modification-only sections from base pillars; deterministic split-label verification against `text.txt` | 7/7 modifications; but entry/exit collapsed to 1 rule each, asset_selection 0 |
| 4 | "one rule per numbered equation" prompt rule; split verification no longer depends on the model's note; exclusion applies to backtesting too | entry 4, exit 5, backtesting 14; split labels carry verbatim evidence; asset_selection still 0 |
| 5 | Prompt: tradable universe in a Data section belongs in asset_selection | asset_selection 4, portfolio has T-bill rule |
| 6 | Same equation rule for the modifications call | Sharpe formula (eq 13) captured in mod_7 |

**Iteration 6 scorecard (mechanical check of each G-id against the spec):**

| Group | Result |
|---|---|
| G-01–G-14 (entry/sizing/exit, all equations) | ✅ all captured, in the right pillars |
| G-15 T-bill cash allocation | ✅ portfolio pillar (was marked absent) |
| G-16 n, k, TargetVol not given | ✅ via guard 2 flags (`TargetVol`, `Exposure`) and per-rule "Parameter not found" notes |
| G-20–G-32 data, splits, PIT, preprocessing | ✅ splits carry verbatim evidence from the paper; no `split_label_requires_verification` left |
| G-40–G-53 (all of Sec 4) | ✅ 7 modifications, each with rules, affected pillars, reported outcome; Sharpe formula captured |
| G-65/G-66 paper's own conclusion | ✅ in each modification's `reported_outcome` and in the assessment weakness ("overfit, failed to generalize") |
| G-17 headline 18.2% / Sharpe 1.39 (cited from original) | ❌ not extracted |
| G-33 "transaction costs not stated" | ❌ backtesting `missing_note` is empty |
| G-60–G-63 table values (Alpha/Beta/Worst/Best) | ❌ not extracted — PDF text flattens the tables so columns cannot be aligned; deliberately not guessed. Needs table-aware extraction in the Research Phase |

**Score: ~42 / 45 (was ~19 / 45).**

Remaining issues:
- Completeness class is still `complete_strategy`. The schema has no class for "mechanics present but core parameters (n, k, TargetVol) not given"; the assessment says `requires_additions`. Human reviewer decision.
- LLM output varies run to run (iteration 3 lost rules iteration 2 had); the prompt rules above reduced but cannot remove this. Re-score after any prompt change.
- Guard 4 flags `perf_3` (a Sharpe figure *mentioned*, not reported) — heuristic, left as a review flag.

### Iterations 7–9 (after `docs/audits/EXTRACTION_GAP_REPORT_2412.14361.md` fixes)

Added `postprocess.py` (dedupe, unique ids, missing-information notes, citation correction), results-chapter exclusion,
backtesting prompt rule, modification `rationale`/`parameters`, validator `VERIFIED FACTS`, leakage no-op filter.

| Run | asset/entry/sizing/risk/exit/portfolio/backtesting rules | modifications |
|---|---|---|
| iter 6 | 5/4/3/5/5/3/25 | 7 |
| iter 7 | 4/4/4/0/5/1/19 | 7 |
| iter 8 | 4/4/3/0/5/1/15 (after dedupe fix, re-applied offline) | 9 |
| iter 9 | 4/4/3/0/5/1/14 | 7 |

Fixed: P1 duplicates, P2 scaffolding rules, P3 missing parameters/costs/tables recorded, P4 assessment (requires_additions, gaps listed),
P5 citation (3.2, p.5), P6 parameters captured for mods 1, 2, 3, 7, P7 unique ids.
Still open: G-17 headline numbers, table values (G-60..63), G-23 1926 vs 2000 note, completeness class stays `complete_strategy`
(no "partial" enum exists), modification count varies 7–9 between runs, mods 4–6 carry no parameters.
