# QuantForge: Strategy Extraction Status

**Audience:** an AI agent picking up this project
**As of:** 2026-12-03
**State:** extraction tested on real papers; four specs approved (Faber since removed); backtest engine not planned or built

Read `AGENTS.md` and `CLAUDE.md` for project rules. Where `CLAUDE.md` disagrees with this file about current state (test counts, call count, pending work), this file is newer.

---

> **2026-12-04:** the Faber tactical allocation paper was removed from the project at the user's request (the paper is too old). Mentions of it below are history; its files, data and database rows are no longer here.

> **2026-12-04, Beat the Market (SSRN 4824172, paper `2744d852-ef53-461c-ae9e-4696cfe16a4f`):** one paid run, $0.0365. Corrected by hand and approved: spec v1 `04909e59-be9e-44db-86ea-923b09af2609` ([review](reviews/intraday_momentum_review.md)). Code fixes (offline, **not confirmed by a live run**): mixed-version warning, missed drawdown/Sharpe warning, "VM of 1" and "Long/Short" false alarms, formulas held inside a rule no longer reported missing, closing rules in risk_management recognised as exits, prompts say the headline version is the strategy. The mixed-version check also fires on the approved Century spec (textbook and adapted channel formulas both in entry) and trend following on stocks (two weight formulas); those specs are unchanged.

## 1. Goal

The user's priority: **the extraction engine must work on any paper and produce data that matches the PDF.** Backtesting comes next.

## 2. What the user has decided

| Topic | Decision |
|---|---|
| Paid runs | Every extraction costs money. Ask before each live run, one paper at a time |
| Review | The user is a breakout trader, not a formula trader. On 2026-12-03 they delegated spec checking and approval to Claude. Check against the PDF pages and record the reviewer as `Claude (delegated by Kushal K R)`. The delegation does not cover paid runs |
| Explaining strategies | Use trading terms: buy, sell, stop-loss, general market trend, position size |
| Generality | Fixes must work for other users and other papers, not only the paper that exposed the fault |
| Default risk | 2% of total capital per trade, stop measured from the buy price. Applies only when the paper has no risk management of its own. A trailing stop alone does not count |
| Formulas | Rebuild from PDF character positions first; page images only as backup |
| Markets | A backtest may use any market, not only the paper's. Choose the market after the engine exists |

## 3. What was built

### 3.1 Pipeline

```
screener (run by scratch/test_extraction.py, not by run_extraction_pipeline)
 → PDF layout checks (split numbers, equation pages, pictured figures)
 → re-segmentation from text.txt (plain, dotted, Roman or capitalised headings)
 → equation rebuild from character positions → page-image transcription (backup)
 → router → keyword boost → cost-section boost
 → grouped pillar extraction + modifications call → one bounded equation retry
 → deterministic post-processing → guards → validator
```

Guards and post-processing make no LLM calls. Details: `docs/spec/STRATEGY_SCHEMA.md` section 7.

### 3.2 Features added (code in `src/quantforge/strategy/`)

| Area | What it does | Main file |
|---|---|---|
| Segmentation | Rebuilds sections from the paper's own headings; keeps very short trading sections | `extraction/segmenter.py` |
| Modifications | Paper variations are stored apart from the base rules; results in those sections are captured | `extraction/extractor.py` |
| Reported results | Separate `reported_results` list, de-duplicated | `extraction/pipeline.py` |
| Post-processing | De-duplication, prose and worked examples out of formulas, analysis and risk rules moved, citation correction, missing information recorded, extension copies removed | `extraction/postprocess.py` |
| Formulas | Position-based rebuild, image backup, replacement of scattered text formulas | `extraction/layout_equations.py`, `extraction/formulas.py` |
| PDF checks | Split digits, equation pages, figures and tables that are pictures | `extraction/pdf_checks.py` |
| Guards, screener, checkpoint | Deterministic checks, cheap pre-screen, resume support | `extraction/guards.py`, `screener.py`, `checkpoint.py` |
| Default risk | `quantforge strategy variant add-default-risk <strategy_id>` | `defaults.py`, `variant_service.py` |
| Review | Approval is blocked until unverified formulas are confirmed (`review approve ... --formulas-checked`; `--yes` does not bypass) | `review.py` |
| CLI | Removed the unimplemented `--resume` and `--clear-checkpoint` options of `batch`, which crashed it | `cli/commands/strategy_extract.py` |

## 4. Approved specs

All are `base` specs in the database (`QUANTFORGE_ENV=production`), approved by `Claude (delegated by Kushal K R)`. Files: `research_library/<paper_id>/strategy/spec_vN.json`.

| Paper (SSRN) | Paper ID | Spec | Style | Review file in `docs/reviews/` |
|---|---|---|---|---|
| A Century of Profitable Industry Trends (4857230) | `7b869e4b-e3b9-45bd-b106-c3e23a077c8c` | v4 `2621d85f-0df9-473e-b53b-2b9fabf8578c` | Daily breakout, long only | `century_industry_trends_review.md` |
| Time Series Momentum (2089463) | `e8927b9f-f2e1-43f5-b134-786e38990716` | v3 `1391d96b-9856-42c2-946a-72a49d6fb615` | Monthly, long and short, futures | `time_series_momentum_review.md` |
| A Profitable Day Trading Strategy / ORB (4729284) | `8bd00cfc-4a26-4ac3-bcdd-1b372f76a3f5` | v2 `b9ced112-9ac9-435b-9241-7039c49681fd` | Intraday opening range breakout | `orb_stocks_in_play_review.md` |
| Does Trend Following Still Work on Stocks? (5084316) | `bd050e2f-6058-4fea-a9ba-740bdbad0f7c` | v2 `441c15a9-0dfe-4305-b4c5-4068748800b6` | Daily all-time-high breakout, long only | `trend_following_stocks_review.md` |

Only these five papers are in the library. On 2026-12-03 the five without an approved spec were removed from the database and `research_library/`, including arXiv 2412.14361 (paper `8784b5a1-38ee-4833-a234-1819388e82e8`, spec rejected: `TargetVol` and channel settings not stated) and four whose specs came from `scratch/phase_gate.py`. Backup: `~/Desktop/QuantForge_removed_papers_2026-12-03/` (folders and database rows). Instructions elsewhere that mention paper `8784b5a1` are out of date.

**No default-risk variant has been created yet.** The 2% rule applies to Century, Time Series Momentum, and trend following on stocks. It does not apply to ORB.

## 5. What testing showed

The first outputs were not usable without fixes. The Century paper took repeated iterations. Each later paper exposed new faults and needed hand correction (stored as a new version with `extracted_by: hybrid`) before approval.

| Test paper | Live runs, approximate cost | Faults found | Fixed |
|---|---|---|---|
| ORB | 2, $0.05 | Headline results missing, false modifications, false "no cost rate", worked example read as formula | Results and false modifications confirmed fixed by the second run |
| Trend following on stocks | 1, $0.03 | Roman-numeral headings split badly, unnumbered equations unseen, scattered formulas, a second equation on a page skipped silently | Offline, covered by tests |
| Faber | 1, $0.02 | Capitalised headings unrecognised (the buy rule would have been dropped), cost statements missed, extension rules copied into base, picture tables unread without warning | Offline. The first was fixed before the run; the other three are **not confirmed by a live run** |

## 6. Known gaps

- **Tables set as pictures are not read.** Their pages are only listed (`extraction_metadata.pictured_figures`, review sheet). Reading them needs a paid vision call.
- Text results tables are partly skipped and vary between runs.
- Page citations are sometimes wrong; only result values are checked against the cited page.
- Starting capital can be missed; a headline strategy can be filed as a modification.
- Some "Parameter not found" notes and guard findings are false positives.
- Rebuilt or image-read formulas must still be compared with the PDF.
- Equal-looking runs differ. Judge a change on several signals, not one run.

## 7. Open decisions (ask the user)

| Question | Detail | Suggestion made |
|---|---|---|
| Extraction model | `scratch/test_extraction.py` uses `gpt-5.4-mini` for all calls; the CLI uses `gpt-6-luna` for all calls | Not decided |
| `scratch/phase_gate.py` | It approves specs by itself | Remove that step |
| `docs/planning/SEED_CORPUS.md` | Contains a wrong SSRN ID (1720139) | Correct it; verify titles of any new ID |
| `CLAUDE.md` / `AGENTS.md` | Do not describe the formula call or the current state | Update |

Architecture V2 must not be started without explicit approval.

## 8. Backtest phase: inputs already settled

The approved plan and roadmap is [docs/planning/BACKTEST_PHASE_PLAN.md](planning/BACKTEST_PHASE_PLAN.md). The paragraph and table below predate it.

**M19 is built (2026-12-03):** contract schema and checker, experiment config and run fingerprint, `backtest_runs` table (migration 003, applied), `quantforge backtest contract check|show`, contracts for Faber and Century ([schema](spec/BACKTEST_CONTRACT_SCHEMA.md)). Both contracts have no errors and wait only for capabilities (M21). The user accepted both tie rules (`faber#1`, `century#7`) and ruled that in future such open choices are theirs to make, never defaulted (`quantforge backtest contract decide`). The user also chooses the cost profile on every run, and reports show it beside the paper's own costs. No cost profile exists yet. No default-risk contract yet. 
**M20 is built (2026-12-03):** data store, checks, preparation and downloads ([data notes](spec/BACKTEST_DATA.md)). Century's data is downloaded and checked; the market benchmark from it matches the paper. **Faber will be tested on ETFs, about 2006 to today** (user's choice); the price files are not yet supplied.
**M21 is built (2026-12-03):** indicators, conditions, sizing, exposure cap and trailing stop (`backtesting/capabilities.py`), and import of the user's own price files. Both contracts are `READY`: the user accepted the suggested Century conventions (average of the first N days; sample standard deviation), recorded in contract version 2.
**M22 is built (2026-12-03):** engine core and cost models ([engine notes](spec/BACKTEST_ENGINE.md)). Each experiment must state `cost_profile`, `missing_bars` and `held_without_price`; no cost profile is defined yet.
**M23 is built (2026-12-03):** contracts now produce orders (entries, exits, trailing stop, sizing, cap) and the 2% variant exists as `faber_gtaa_default_risk.json` and `century_industry_trends_default_risk.json`; the user chose not to sell on an exact touch. An early Century run matches the paper closely (18.25% a year against 18.2%; table in the engine notes) but is not the M26 reproduction. 
**M24 is built (2026-12-03):** `quantforge backtest run|report|compare`, metrics, paper comparison ([run notes](spec/BACKTEST_RUNS.md)). 
**Default stop (user, 2026-12-03):** a close below the 2% level sells; the 2.5% level sells on touch (open if it gaps below); an exact touch of 2% does not sell. Built, in both `*_default_risk.json` contracts.
**M26 passed (2026-12-03):** Century reproduced (18.25% / 1.38 / 33.4% against 18.2% / 1.39 / 33%); with the user's 0.10% cost 15.04%. Century's 2% variant cannot run on industry returns (no daily lows). 
**M25 done (2026-12-03):** Faber on ETFs 2007-04 to 2026-11: 4.79% a year, Sharpe 0.48, drawdown 10.8% at 0.10% cost, against 5.12%, 0.28, 46.6% for holding the same five. Next: M27 (time series momentum; needs futures data, the user's decision). Tests: see section 9.

**Indian data (2026-12-03):** resumable NSE daily-file download and reader built; full download not run. See [docs/planning/NSE_DATA_PLAN.md](planning/NSE_DATA_PLAN.md).

**India test (2026-12-03):** Century rules on 8 NSE sector indices 2012-2026: 11.46% a year, drawdown 23.7% at 0.10% cost, against Nifty 50 11.64%, 38.4% ([runs](spec/BACKTEST_RUNS.md)).

**Nothing is planned or built.** The user asked for this document before planning. The last proposal, not yet accepted: write a plan for review before any code, and build first on Faber (monthly, five assets, no formulas), then Century.

| Strategy | Decision or caution |
|---|---|
| Century | Review suggestions 1-6 accepted (compare next close with the stop fixed the day before; initial stop = lower band on buy day; test signal-close and next-close fills; 14-day standard deviation; N = assets available that day; report with and without slippage). Market hedge left out |
| Time Series Momentum | Size with σ(t−1) although the formulas print σ(t); zero past return stays flat; report gross exposure before choosing a cap; costs per asset class, with and without; test month-end and next-day fills; 2% stop entry price = start of the current long or short run |
| Trend following on stocks | The paper prints `max(1, 2/W)` for the leverage cap; use `min`. The 2% stop practically never triggers |
| ORB | Relative volume formula prints day t−1 inside the sum; use the previous 14 days. Needs 5-minute data including delisted stocks. No slippage assumption found |

The approved base spec keeps formulas as printed. Corrections above are backtest implementation choices.

## 9. How to work on it

```bash
python3 -m pytest -q      # 2026-12-03, with NSE data tests: 1244 passed, 5 skipped

# Add a manually downloaded SSRN PDF
quantforge research ingest --file <pdf> --source ssrn --source-id <id> --process

# Live extraction (PAID, ask first). Writes JSON only, not the database
PAPER_ID=<uuid> PAPER_TITLE="<title>" ITERATION=<name> python3 scratch/test_extraction.py
```

- Output snapshots: `scratch/iterations/iter<name>_strategy_spec.json`.
- Check new segmentation and post-processing for free by replaying saved text and specs before any paid run.
- `APPROVED` specs can only move to `SUPERSEDED`.
- Not in git (`.gitignore`): `research_library/`, `scratch/iterations/`, PDFs in the project root, `.claude/`. Approved specs therefore exist only on the user's machine and in the local database.
- The user commits to GitHub themselves (2026-12-03). Commit only when asked.
