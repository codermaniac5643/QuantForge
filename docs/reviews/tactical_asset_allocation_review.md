# Strategy Review: A Quantitative Approach to Tactical Asset Allocation

| | |
|---|---|
| Author | Faber (SSRN 962461) |
| Approved spec | version 2, `4a548239-6c40-4d16-ba56-3b701d63fabb` (approved 2026-12-03 by Claude on your delegation) |
| PDF | `research_library/74fbf071-08f9-49e5-a14d-cdbc9c72f702/ssrn-962461.pdf` |
| Type | Monthly, long or cash, 10-month moving average trend following |
| Main test | Five asset classes, 1973 to 2012 |

Page numbers are PDF pages.

## Rules

| | Rule | Page |
|---|---|---|
| **What to trade** | S&P 500, foreign developed stocks (MSCI EAFE), US 10-year government bonds, commodities (GSCI), real estate (NAREIT) | 15, 29 |
| **Buy** | Month-end price is above the 10-month simple moving average | 21 |
| **Sell** | Month-end price is below the 10-month average. Move to cash | 21 |
| **When** | Checked once a month on the last day. Fill at that day's close | 22 |
| **Stop-loss** | None found | |
| **Trend filter** | Each asset's own 10-month average. No separate market filter | 21, 29 |
| **Position size** | 20% of capital per asset. An asset on a sell signal leaves its 20% in cash | 29 |
| **Rebalance** | Monthly | 55 |
| **Cash** | Earns 90-day Treasury bill rate | 22 |
| **Costs** | Taxes, commissions and slippage excluded from results | 22 |

## Results

| Test | Yearly return | Volatility | Sharpe | Max drawdown | Page |
|---|---|---|---|---|---|
| Timing, 5 assets, 1973-2012 (base) | 10.48% | 6.99% | 0.73 | -9.54% | 32 |
| Buy and hold, 5 assets, 1973-2012 | 9.92% | 10.28% | 0.44 | -46.00% | 32 |
| Timing, 2006-2012 (out of sample) | 6.01% | 7.27% | 0.61 | -9.42% | 34 |
| Buy and hold, 2006-2012 | 3.94% | 14.96% | 0.16 | -46.00% | 34 |
| S&P 500 timing, 1901-2012 | 10.18% | 11.97% | 0.55 | -50.29% | 23 |
| S&P 500 buy and hold, 1901-2012 | 9.32% | 17.87% | 0.32 | -83.46% | 23 |

Moving average length (pages 33): 3, 6, 9 and 12 months returned 9.54%, 10.30%, 10.73% and 10.59%.

## Variations in the paper (kept apart from the base rules)

| Variation | Yearly return | Sharpe | Max drawdown | Pages |
|---|---|---|---|---|
| 13 asset classes | 12.04% | 0.94 | -10.74% | 42-45 |
| 13 assets, cash in 10-year bonds | 13.41% | 0.98 | -11.90% | 46 |
| Conservative allocation | 12.94% | 1.01 | -10.72% | 48, 52 |
| Aggressive: strongest 6 of 13 | 17.76% | 1.06 | -23.43% | 50, 52 |
| Aggressive: strongest 3 of 13 | 19.10% | 0.92 | -20.29% | 50, 52 |
| 2x leverage | 18.86% | 0.93 | -23.67% | 50, 52 |

"Strongest" means ranked by the average of the 1, 3, 6 and 12-month returns, and held only while above the long-term average.

## Your 2% default stop

The paper has no stop, so your rule applies. A 20% position loses 2% of total capital when the price falls **10% below the buy price**. Unlike in the trend following stocks paper, this stop will trigger at times, so the backtest should report results with and without it.

## What you should know

- **All results tables in this PDF are pictures.** The engine did not read them. I typed the tables above and the 13-asset allocations from the page images.
- The paper is not fully consistent: page 24 gives the 1930s buy-and-hold drawdown as 83.66%, the table on page 23 shows a maximum of 83.46%. Page 47's title says 1973-1981, its table says 1973-1982.
- The 13-asset test uses four French-Fama US stock portfolios, emerging stocks, four bond series, gold, commodities and real estate (page 43).

## Corrections made in version 2

- Removed three rules about variations that had been copied into the base strategy (13 assets, 2x leverage, bond cash).
- Added the cost exclusion, cash rate and practical fee estimates.
- Corrected one page citation (monthly rebalancing).
- Added the allocation tables and results tables; removed general market commentary that had been listed as results.
- Made 2x leverage its own variation.

## Open backtest question (raised while writing the contract)

| # | Question | Suggested choice | Your decision |
|---|---|---|---|
| 1 | What if the month-end close exactly equals the 10-month average? | Keep the current position or cash | **Accepted** by you (2026-12-03) |

## Verdict

Approved. The buy and sell rules, timing and sizing match the PDF and are complete enough to backtest.
