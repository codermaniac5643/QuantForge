# QuantForge: Strategy Extraction Status

**Audience:** an AI agent picking up this project
**As of:** 2026-12-03
**State:** extraction tested on real papers; five specs approved; backtest engine not planned or built

Read `AGENTS.md` and `CLAUDE.md` for project rules. Where `CLAUDE.md` disagrees with this file about current state (test counts, call count, pending work), this file is newer.

---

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
| A Quantitative Approach to Tactical Asset Allocation / Faber (962461) | `74fbf071-08f9-49e5-a14d-cdbc9c72f702` | v2 `4a548239-6c40-4d16-ba56-3b701d63fabb` | Monthly 10-month average, long or cash | `tactical_asset_allocation_review.md` |

Only these five papers are in the library. On 2026-12-03 the five without an approved spec were removed from the database and `research_library/`, including arXiv 2412.14361 (paper `8784b5a1-38ee-4833-a234-1819388e82e8`, spec rejected: `TargetVol` and channel settings not stated) and four whose specs came from `scratch/phase_gate.py`. Backup: `~/Desktop/QuantForge_removed_papers_2026-12-03/` (folders and database rows). Instructions elsewhere that mention paper `8784b5a1` are out of date.

**No default-risk variant has been created yet.** The 2% rule applies to Century, Time Series Momentum, trend following on stocks and Faber. It does not apply to ORB.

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
| Screener on error | Code proceeds; `CLAUDE.md` and 3 tests expect skip | Keep proceeding, update the tests |
| Extraction model | `scratch/test_extraction.py` uses `gpt-5.4-mini` for all calls; the CLI uses `gpt-6-luna` for all calls | Not decided |
| `scratch/phase_gate.py` | It approves specs by itself | Remove that step |
| `docs/planning/SEED_CORPUS.md` | Contains a wrong SSRN ID (1720139) | Correct it; verify titles of any new ID |
| `CLAUDE.md` / `AGENTS.md` | Do not describe the formula call or the current state | Update |

Architecture V2 must not be started without explicit approval.

## 8. Backtest phase: inputs already settled

**Nothing is planned or built.** The user asked for this document before planning. The last proposal, not yet accepted: write a plan for review before any code, and build first on Faber (monthly, five assets, no formulas), then Century.

| Strategy | Decision or caution |
|---|---|
| Century | Review suggestions 1-6 accepted (compare next close with the stop fixed the day before; initial stop = lower band on buy day; test signal-close and next-close fills; 14-day standard deviation; N = assets available that day; report with and without slippage). Market hedge left out |
| Time Series Momentum | Size with σ(t−1) although the formulas print σ(t); zero past return stays flat; report gross exposure before choosing a cap; costs per asset class, with and without; test month-end and next-day fills; 2% stop entry price = start of the current long or short run |
| Trend following on stocks | The paper prints `max(1, 2/W)` for the leverage cap; use `min`. The 2% stop practically never triggers |
| ORB | Relative volume formula prints day t−1 inside the sum; use the previous 14 days. Needs 5-minute data including delisted stocks. No slippage assumption found |
| Faber | 2% stop sits 10% below the buy price on a 20% position and will sometimes trigger: report with and without |

The approved base spec keeps formulas as printed. Corrections above are backtest implementation choices.

## 9. How to work on it

```bash
python3 -m pytest -q      # 2026-12-03: 980 passed, 5 skipped, 3 failed (screener, see section 7)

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
