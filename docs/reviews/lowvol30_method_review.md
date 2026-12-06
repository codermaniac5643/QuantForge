# Rule Review: Nifty100 Low Volatility 30, and a half-and-half mix

| | |
|---|---|
| Source | NSE Indices, [Methodology Document for Equity Indices](https://www.niftyindices.com/Methodology/Method_NIFTY_Equity_Indices.pdf), November 2026 edition, section 17 (PDF pages 191-193) |
| Status | Rules written 2026-12-06 by the agent, before any run. Owner approved building and testing it the same day (steps 2 to 4 of [the plan](../planning/NEXT_STEPS_PLAN.md)). No database spec was written; the rules file says so |

This is the index's rule book as it stands in November 2026, not a research paper. Older versions may have differed.

## The rules

| Part | Rule (page) |
|---|---|
| Who may be chosen | In the Nifty 100; listed one year; twelve months after a scheme of arrangement; in F&O; not a DVR share (191-192) |
| Volatility | Standard deviation of daily log price returns over one year (192) |
| Choosing | The 30 least volatile. Reviewed quarterly on data to the last trading day of February, May, August and November. A member still in the 60 least volatile stays; the best-ranked others fill the places (192) |
| Weights | Proportional to 1 / volatility. A share traded less than the least traded Nifty 50 share (six-month average turnover) is capped at 3%; the excess goes to the others in proportion (192) |

## Stand-ins

All rely on the owner's decisions of 2026-12-05 for the Momentum 30 rebuild, except the first, which is the agent's choice for the owner to confirm before any final test.

| # | The method needs | We use |
|---|---|---|
| 1 | The Nifty 100 on each date | The 100 most traded stocks over six months to the score date, excluding funds and DVR shares |
| 2 | Effective dates | Trade at the close of the last trading day of March, June, September and December, scored on data to the end of the month before |
| 3 | F&O availability | NSE's F&O file for the trade date, now downloaded for March, June, September and December |
| 4 | Free-float weights | Not used by this method |
| 5 | The least traded Nifty 50 share | Lowest six-month average traded value among the shares flagged as Nifty 50 on the score date |

## The mix

Half the money follows the Momentum 30 rebuild and half the Low Volatility 30 rebuild. Each half is restored to 50% at every review of either strategy, so four times a year. Orders are netted: a share in both halves is traded once.

## The test, written before any run

- Period: 2011 to 2022 only (design and validation). 2023-2026 is not touched.
- Costs: `india_dhan_delivery`, and `india_dhan_delivery_double` as a stress test. Benchmark: Nifty 200 with dividends (our figures leave dividends out).
- Each rule set is run once. If a result is poor, nothing is changed and rerun.
- A candidate goes to a final test (2023-2026, frozen first, run once) only if, with Dhan costs, it keeps its worst fall within 35% over the whole run and in each of the design and validation periods, **and** beats the benchmark's yearly return even with doubled costs, **and** beats the benchmark on at least one of Sharpe ratio and return / drawdown. Every candidate that meets this goes to the final test; none is picked afterwards.
- Whatever happens is written down, including a decision not to run the final test.

## Outcome (2026-12-06)

Low volatility: 10.73% a year, worst fall 34.3%. Mix: 12.28%, worst fall 32.8%. Both stayed within 35%, but neither beat the Nifty 200's 12.13% and 12.61% with doubled costs. **No final test was run.** Figures, capital and rolling windows are in [the run notes](../spec/BACKTEST_RUNS.md). The pre-written rule compared price-only figures with a benchmark that includes dividends.
