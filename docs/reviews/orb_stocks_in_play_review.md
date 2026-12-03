# Strategy Review: Opening Range Breakout on Stocks in Play

| | |
|---|---|
| Paper | A Profitable Day Trading Strategy For The U.S. Equity Market (Zarattini, Barbon & Aziz, SSRN 4729284) |
| Approved spec | version 2, `b9ced112-9ac9-435b-9241-7039c49681fd` (approved 2026-12-03 by Claude on your delegation) |
| PDF | `research_library/8bd00cfc-4a26-4ac3-bcdd-1b372f76a3f5/ssrn-4729284.pdf` |
| Type | Intraday, long and short |
| Tested | US stocks (NYSE, Nasdaq), 2016 to 2023 |

Page numbers are PDF pages.

## Rules

| | Rule | Page |
|---|---|---|
| **Which stocks** | Open above $5; 14-day average volume at least 1,000,000 shares; 14-day ATR above $0.50 | 9 |
| **Stocks in play** | Relative volume of the first 5 minutes at least 100%; trade the 20 highest | 15 |
| **Direction** | First 5-minute candle up: long only. Down: short only. Open equals close: no trade | 6, 9 |
| **Buy / sell short** | Stop order at the 5-minute high (long) or 5-minute low (short) | 9 |
| **Stop-loss** | 10% of the 14-day ATR from the entry price | 7, 9 |
| **Exit** | Close of day (4:00 pm ET) if not stopped | 9 |
| **Position size** | A stopped trade loses 1% of the capital given to that position; leverage at most 4x | 10, 16 |
| **Market trend filter** | None found | |
| **Costs** | $0.0035 per share; $25,000 starting capital | 10 |

Your 2% default stop does not apply: the paper has its own stop from the entry price.

**Relative volume** = today's first-5-minute volume ÷ average of that volume over the previous 14 days. The paper prints "day t−1" inside the sum; I read this as a typo.

## Results the paper reports (2016 to 2023, after commissions)

| Version | Total return | Yearly return | Sharpe | Win rate | Max drawdown |
|---|---|---|---|---|---|
| All eligible stocks | 29% | 3.2% | 0.48 | 41.4% | 13% |
| **With stocks in play, 5-minute** | **1,637%** | **41.6%** | **2.81** | 48.4% | 12% |
| 15-minute | 272% | 17.4% | 1.43 | 44.7% | 11% |
| 30-minute | 21% | 2.3% | 0.21 | 42.4% | 35% |
| 60-minute | 39% | 4.1% | 0.40 | 42.3% | 21% |
| S&P 500 | 198% | 14.2% | 0.78 | 54.9% | 34% |

## Cautions before trusting the results

- I found no slippage assumption. Breakout stop orders in busy stocks often fill worse than the trigger price, and the stop is tight.
- The stocks-in-play filter turns a weak system into a strong one; test it independently.
- The per-stock best and worst tables are not in the spec.

## What the backtest will need

5-minute intraday data for a broad stock universe, including delisted stocks, and daily data for ATR and average volume.
