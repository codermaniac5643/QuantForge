# Adding dividends to the stock strategies

**Date:** 2026-12-06. **Decision:** owner, "add dividends and rerun". The owner had earlier skipped dividends; the comparison with a total-return benchmark made them necessary, and the plan of 2026-12-04 required them before such a comparison.

## How dividends are counted

| Part | Rule |
|---|---|
| Source | NSE corporate action notices in the daily files, equity series only. Amounts are read from the wording ("DIV - RS 15 PER SH", "INT DIV RE 0.53 PER SHARE" and similar) |
| When | Cash arrives on the ex-date. A share counts if it was held at the close before. A purchase made on the ex-date does not receive it; a sale made on the ex-date still does |
| Amount | Per share as traded on that day, times the shares held before any split or bonus of the same day |
| After that | Cash waits until the next review, when it is invested like any other money. Cash earns nothing meanwhile (the benchmark reinvests at once) |
| Not counted | Tax on dividends (the benchmark is before tax), notices with no amount, notices with no ex-date, redemptions, preference dividends, buy-backs |
| Corrected notices | The same share, amount and a nearby ex-date (45 days) counts once, with the ex-date from the latest notice |

Every notice left out is listed in the adjusted-prices report, never guessed.

## Check against the index

The dividends of the Nifty 50 members, weighted by traded value, are compared year by year with the gap between the Nifty 50 total-return and price indices. A large mismatch means the parsing is wrong; it is a rough check, not an exact one.

## The test, written before the rerun

Same as [the earlier rule](lowvol30_method_review.md), now with dividends in our figures:

- Strategies: the Momentum 30 rebuild and the half-and-half mix, 2011 to 2022 only, Dhan costs and doubled costs, benchmark Nifty 200 with dividends. Each is run once.
- The mix goes to a final test (2023-2026, frozen first, once) only if, with Dhan costs, its worst fall stays within 35% over the whole run and in each of the design and validation periods; **and** it beats the benchmark's yearly return even with doubled costs; **and** it beats the benchmark on at least one of Sharpe ratio and return / drawdown.
- **Momentum alone cannot have a final test:** its 2023-2026 was already run and seen. The mix's final period is also not fully clean, since half of it is the momentum strategy whose 2023-2026 was seen. Any final result for the mix says so.
- Adding dividends came after seeing the results without them, which failed on return. It is a correction of a known measurement bias, not a change to a rule, but it is a second look and every run is logged as a trial.
- Nothing is tuned after seeing the result.

## Outcome (2026-12-06)

The check against the index matched (average yield 1.48% against 1.35%). With dividends the mix passes all four marks at both cost levels and qualifies for a final test; momentum alone misses the drawdown limit. Figures and capital are in [the run notes](../spec/BACKTEST_RUNS.md). The final test has not been run.
