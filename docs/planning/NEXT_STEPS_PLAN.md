# What to do next (2026-12-06)

**Audience:** the project owner, and agents continuing the work.
**Starting point:** the final-period test is spent for both strategies ([results](../spec/BACKTEST_RUNS.md)), and the paper account (step 1) works ([bot plan](PAPER_BOT_PLAN.md)).

## 1. What the owner noticed, measured

The owner saw that the momentum strategy looks good over a decade but not in single years. Every window of the full run (mid-2011 to December 2026, Dhan costs) was compared with its index, which includes dividends while the strategy does not. Windows overlap, so they are not independent tries.

| Window | Momentum rebuild: share of windows beating the Nifty 200 | Sector breakout: share beating the Nifty 50 |
|---|---|---|
| 1 year | 59% | 29% |
| 2 years | 58% | 26% |
| 3 years | 71% | 16% |
| 5 years | 81% | 11% |
| Calendar years | 8 of 15 | 4 of 14 |

- **Momentum:** the owner is right. It wins more often the longer it is held. Its median yearly pace over five years was 15.7%, so ₹10 lakh became about ₹20.7 lakh; the worst five-year pace was 1.4%, so ₹10 lakh became about ₹10.7 lakh. It also waited up to 2.3 years to regain a peak, against 1.4 years for the index.
- **Sector breakout:** the opposite. It beats its index less often the longer it is held. It is not a "good over a decade" strategy, so it should not take a place in the bot on that argument.

## 2. What follows

1. **Momentum is a small, slow edge** (about 1.3 to 1.5 points a year over the Nifty 200 in the runs) with deep falls. It is honest to present it that way, with these windows.
2. **2023-2026 can no longer test anything we change.** The only unseen data left is the future, so paper trading is the real final exam, and it should start early.
3. **One unseen period remains for new strategies built from untouched ideas:** the factor indices for low volatility and the half-and-half mix were never examined on 2023-2026. A rebuild of them can still get one clean final test, if its rules are written and frozen first.

## 3. Plan

| Order | Work | Why | Done when |
|---|---|---|---|
| 1 | Add rolling-window results (1, 3 and 5 years) to `research evaluate` | Answers the owner's point for every strategy, uses no new test | Evaluation files show the table above |
| 2 | Write the Low Volatility 30 rules from NSE's method; extend the ranking engine to score by low volatility and weight by inverse volatility | Lower falls; the official index passed all four marks in validation | Rules file approved; picks checked on 2011-2022 |
| 3 | Run low volatility, and a 50/50 mix of momentum and low volatility, on 2011-2022 only, with Dhan costs; rules and rebalance rule declared first | The mix cut the official index's fall from 34% to 31.5% in validation | Evaluation shows all marks, rolling windows and costs |
| 4 | If step 3 looks sound: freeze, run 2023-2026 once, report whatever it shows | A clean test | Result written down either way |
| 5 | Paper bot step 2: daily data update and signals; open the momentum paper account for the 31 December 2026 review | Starts the real out-of-sample record | The account holds 30 shares after the review |
| 6 | Paper bot step 3: live Upstox prices | Needs the owner's API keys | A full session recorded |
| 7 | Agents (data checker, risk watcher, trade explainer), then the frontend | Owner's goal | Separate plans |

Side track, from earlier plans and not blocking: backtest the approved stock trend-following (breakout) spec once the engine can run it, and the extraction improvements in `docs/planning/EXTRACTION_IMPROVEMENTS.md`.

## 4. Decisions for the owner

1. **Decided 2026-12-06: the sector breakout is dropped from the bot.** It beats its index in about a quarter of one-year windows and a tenth of five-year windows, and paid 4.3% of capital in costs in one year of replay. Keeping it as a labelled comparison is possible.
2. **Decided 2026-12-06: steps 2 to 4 approved.** Outcome: both candidates failed the test written beforehand, so no final test was run ([results](../spec/BACKTEST_RUNS.md)). Dividends were then added (2026-12-06); with them the mix passed all four marks and qualified for one final test, which was run on 2026-12-06 and passed all four with Dhan costs (three with doubled costs); see the run notes.
3. Dividends stay out for now (decided); the benchmark's dividends make every comparison look worse for us than it is.
4. Where the bot runs, and the agents' spending limit (open in the bot plan).
