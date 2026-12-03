# Manual Review: A Century of Profitable Industry Trends

| | |
|---|---|
| Authors | Zarattini & Antonacci (SSRN 4857230) |
| Approved spec | version 4, `2621d85f-0df9-473e-b53b-2b9fabf8578c` (approved 2026-12-03 by Claude on your delegation; formulas retyped against the PDF) |
| PDF | `research_library/7b869e4b-e3b9-45bd-b106-c3e23a077c8c/ssrn-4857230.pdf` |
| Direction | Long only (no short trades in the base strategy) |
| Timeframe | Daily, using closing prices only |
| Universe | 48 US industry portfolios (Kenneth French data); 31 sector ETFs in the paper's replication |

Page numbers refer to the PDF. Rule IDs in brackets point to the spec.

---

## 1. When to BUY (p.6–8)

Check each industry separately at the daily close.

**Buy when:** today's close ≥ yesterday's Upper Band.

**Upper Band** = the **lower** of these two lines `[entry_11, entry_12]`:

| Line | Definition |
|---|---|
| Donchian upper (20) | Highest close of the last 20 days |
| Keltner upper (20, 2) | 20-day EMA of close + 1.4 × 2 × average absolute daily price change over 20 days |

Taking the lower line means a breakout on **either** indicator triggers the buy.

The `1.4 × average price change` term is the paper's substitute for ATR, because its industry data has closing prices only (p.7).

- [ ] Verified against the paper

## 2. When to SELL (p.10–12)

**Sell when:** the close crosses below the trailing stop. The whole position is closed and the cash goes into 1-month Treasury bills. `[exit_3, exit_5]`

There is no profit target and no time-based exit in the paper.

- [ ] Verified against the paper

## 3. STOP-LOSS

### 3a. The paper's trailing stop (p.10–11)

**Lower Band** = the **higher** of these two lines `[exit_1]`:

| Line | Definition |
|---|---|
| Donchian lower (40) | Lowest close of the last 40 days |
| Keltner lower (40, 2) | 40-day EMA of close − 1.4 × 2 × average absolute daily price change over 40 days |

**Trailing stop** = max(previous stop, Lower Band). It moves up and never down. `[exit_2]`

- [ ] Verified against the paper

### 3b. QuantForge 2% safety stop (not from the paper)

Your rule: the loss from the buy price may cost at most 2% of total capital. It applies because the paper has no stop measured from the buy point. **It is not in version 3**; it is added as a separate variant after you approve the base spec.

`safety stop = buy price × (1 − 0.02 / position weight)`

The higher of this stop and the trailing stop is in force.

| Position size (% of capital) | Safety stop sits this far below the buy price |
|---|---|
| 3% | 66.7% |
| 5% | 40% |
| 10% | 20% |
| 25% | 8% |

**Review point:** with 48 industries, positions are usually small (see section 5). At those sizes the safety stop sits far below the buy price, so the paper's trailing stop will normally trigger first. The safety stop only matters for large positions.

- [ ] I accept that the 2% stop will rarely trigger on this strategy

## 4. GENERAL MARKET TREND required for trading

**The paper requires none.** There is no market filter: no condition on the overall market has to be true before buying. The trend test is applied to each industry on its own (section 1). In weak markets, exposure falls because individual industries stop out. The paper reports average exposure ranging from 18% (1933) to 195% (1955) on a 1-year rolling basis (p.16–17).

### Optional market hedge (p.24–26), not part of the base strategy

| | Rule |
|---|---|
| Turn on | Market index closes below its Lower Band (Donchian 40 / Keltner 40, 2) |
| Action | Short the market |
| Size | Short weight = 14-day volatility of current holdings ÷ 14-day volatility of the market |
| Turn off | All industry positions are closed, or the market exceeds its short trailing stop: min(previous short stop, market Upper Band) |

The paper's verdict: no significant advantage. Compared with the base strategy:

| | Base | With hedge |
|---|---|---|
| Annual return (IRR) | 18.2% | 17.7% |
| Volatility | 12.6% | 12.3% |
| Sharpe ratio | 1.39 | 1.39 |
| Maximum drawdown | 33% | 28% |

- [x] Decision: leave the hedge out of the base test; try it later as a variant (delegated, 2026-12-03)

## 5. POSITION SIZE (p.9–10)

**Step 1: weight for each industry that is in a trend** `[size_2, size_3, size_4]`

`weight = (1.5% ÷ N) ÷ σ`

- `N` = number of assets in the universe (48 industries)
- `σ` = 14-day volatility of that industry's daily returns
- An industry that is not in an uptrend gets zero weight

**Step 2: leverage cap** `[size_5, size_6]`

If all weights add up to 200% or more:

`final weight = weight ÷ (sum of all weights) × 200%`

**Step 3:** recalculate and rebalance every day at the close. `[exit_4, port_4]`

**Examples with N = 48** (calculated for this review):

| Daily volatility σ | Weight per industry |
|---|---|
| 0.5% | 6.25% |
| 1.0% | 3.13% |
| 2.0% | 1.56% |

- [ ] Verified against the paper

## 6. Costs and cash

| Item | Paper's assumption |
|---|---|
| Idle cash | Earns the 1-month Treasury bill rate (p.12) |
| Borrowing for leverage | Costs the 1-month Treasury bill rate (p.12) |
| Main 100-year test | No commissions, no slippage |
| ETF test (2005–2024) | $0.0035 per share (p.28) |
| Rebalance threshold (ETF test, optional) | Resize only if the share change reaches the threshold; tested at 0% to 30% (p.30–32) |

Reported results for comparison: IRR 18.2%, volatility 12.6%, Sharpe 1.39, maximum drawdown 33% (1926–2024, **before costs**). The ETF version returned 7.7% with Sharpe 0.61 (2005–2024).

## 7. What the paper leaves unclear (your decisions)

| # | Question | Suggested choice | Your decision |
|---|---|---|---|
| 1 | The text says the stop used on day t+1 includes the Lower Band computed at the **end** of day t+1. Used literally, the stop would rely on data not yet known during that day. | Compare day t+1's close with the stop fixed at the end of day t | **Accepted** (2026-12-03, delegated) |
| 2 | The starting value of the trailing stop on the buy day is not stated. | Lower Band on the buy day | **Accepted** (2026-12-03, delegated) |
| 3 | The fill price is not stated. | Fill at the signal day's close, and separately test the next day's close | **Accepted** (2026-12-03, delegated) |
| 4 | The volatility formula for σ is not given. | Standard deviation of the last 14 daily returns | **Accepted** (2026-12-03, delegated) |
| 5 | `N` when some assets have no data yet (ETFs start on different dates). | Number of assets available on that day | **Accepted** (2026-12-03, delegated) |
| 6 | Slippage is mentioned but no rate is given. | Choose a rate and report results with and without it | **Accepted** (2026-12-03, delegated) |
| 7 | What if the close exactly equals the trailing stop? (raised while writing the backtest contract) | Stay in the trade; sell only on a close below it | **Accepted** by you (2026-12-03) |

The suggested choices are mine, not the paper's.

Note on question 1: the p.10 text says the Lower Band at the end of day t+1, but Equation 12 on p.11 uses the Lower Band at day t. The equation supports the accepted choice.

## 8. Spec entries that are not trading rules

These are not trading rules:

- `size_8`, `port_6`, `port_7`: comparison portfolios the paper uses to measure each component's contribution (p.20–23)
- `exit_4`, `exit_5`: daily rebalancing and cash handling, not sell signals
- `entry_1`, `entry_2`: the textbook ATR version of Keltner; the paper trades the adapted version (`entry_3`, `entry_4`)

## 9. Verdict

- [x] Approved as version 4 (Claude, delegated, 2026-12-03)

Notes:

