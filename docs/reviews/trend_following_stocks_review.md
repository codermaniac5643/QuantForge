# Strategy Review: Does Trend Following Still Work on Stocks?

| | |
|---|---|
| Authors | Zarattini, Pagani & Wilcox (SSRN 5084316) |
| Approved spec | version 2, `441c15a9-0dfe-4305-b4c5-4068748800b6` (approved 2026-12-03 by Claude on your delegation) |
| PDF | `research_library/bd050e2f-6058-4fea-a9ba-740bdbad0f7c/ssrn-5084316.pdf` |
| Type | Daily, long only, all-time-high breakout |
| Portfolio test | Russell 3000 stocks, January 1991 to October 2024 |

Page numbers are PDF pages.

## Rules

| | Rule | Page |
|---|---|---|
| **Which stocks** | In the Russell 3000; price above $10; 42-day average dollar volume above $1 million (adjusted for inflation) | 18 |
| **Buy** | The close reaches or beats the highest adjusted close in the stock's history. Buy at the next open | 5, 18 |
| **Stop** | All-time high × (1 − ATR/close) to the power 10, using the 42-day ATR. It only moves up | 6, 20 |
| **Sell** | A close below the stop. Sell at the next open (no resting stop order) | 6, 20 |
| **Position size** | (30% ÷ the stock's 42-day annual volatility) × 1 ÷ the larger of 200 and the number of holdings | 19 |
| **Leverage** | At most 200%; scale all positions down together | 19 |
| **Market trend filter** | None found | |
| **Costs** | $0.0035 per share (minimum $0.35, doubled on sells), market-impact slippage, interest on cash and borrowing | 26–27 |

How far the stop starts below the high (calculated for this review):

| ATR as share of price | Stop below the all-time high |
|---|---|
| 2% | 18% |
| 3% | 26% |
| 5% | 40% |

## Error in the paper

Page 19 prints the leverage cap as `weight × max(1, 2/total)`. That never reduces anything. The paper's own text and example need `min(1, 2/total)`. The spec keeps the printed formula with a note; the backtest should use `min`.

## Your 2% default stop

The paper's stop trails the all-time high, so under your rule the 2% safety stop applies. In practice it should almost never trigger: a stock with 20% annual volatility gets about 0.75% of capital (before any leverage scaling), and a position smaller than 2% of capital cannot lose 2% of capital.

## Results

Single trades, all U.S. stocks since 1950, about 66,000 trades, after 0.50% per round trip (pages 11–16):

| Win rate | Average winner | Average loser | Average trade | Winners' average holding |
|---|---|---|---|---|
| 43.90% | 1.90R | −0.70R | 0.50R | 370 days |

Fewer than 7% of trades produced all the profit.

Portfolio, 1991 to 2024 (pages 27 and 32):

| Version | Yearly return | Sharpe | Max drawdown |
|---|---|---|---|
| Theoretical, no costs | 15.02% | 0.85 | 31.75% |
| $100,000 with costs | 2.45% | 0.06 | 39.79% |
| $100,000 with costs and turnover control | 12.97% | 0.75 | 32.97% |
| $10 million with costs | 12.53% | 0.70 | 34.29% |
| Market | 11.18% | 0.54 | 54.68% |

## Cautions

- Costs decide this strategy for small accounts. The turnover control that rescues it is only outlined (page 29); a footnote refers readers to the authors for details, so it cannot be copied exactly.
- It holds a very large number of small positions.

## What the backtest will need

Daily data including delisted stocks, adjusted and unadjusted prices, historical Russell 3000 membership, and CPI.
