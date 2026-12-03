# Manual Review: Time Series Momentum

| | |
|---|---|
| Authors | Moskowitz, Ooi & Pedersen (SSRN 2089463) |
| Approved spec | version 3, `1391d96b-9856-42c2-946a-72a49d6fb615` (approved 2026-12-03 by Claude on your delegation; formulas checked against the PDF) |
| PDF | `research_library/e8927b9f-f2e1-43f5-b134-786e38990716/ssrn-2089463.pdf` |
| Direction | Long **and** short |
| Timeframe | Monthly signal and holding period; volatility from daily returns |
| Universe | 58 futures and forwards: 24 commodities, 12 currency pairs, 9 equity indices, 13 government bonds |
| Sample | Data 1965–2009; main strategy January 1985 – December 2009 |

**Page numbers are the PDF viewer's page count, not the number printed on the page** (printed = viewer − 2). Rule IDs in brackets point to the spec.

| Formula | PDF viewer page | Printed on the page | Paper's equation number |
|---|---|---|---|
| Volatility estimate | 13 | 11 | (1) |
| Return of one contract | 18 | 16 | (5) |
| Diversified portfolio return | 19 | 17 | not numbered |

---

## 1. When to BUY, and when to SELL SHORT (p.15–18)

At the end of each month, for each contract, look at its **excess return over the past 12 months** `[entry_1, entry_3]`.

| Past 12-month excess return | Action |
|---|---|
| Positive | Go long |
| Negative | Go short |

The paper tests other look-back and holding periods. Its headline strategy, "TSMOM", uses 12 months and 1 month (p.18).

- [ ] Verified against the paper

## 2. When to EXIT

Hold for **1 month**, then apply the rule again `[exit_1, exit_2]`. A position closes or flips only through the new monthly signal. I found no profit target.

- [ ] Verified against the paper

## 3. STOP-LOSS

### 3a. From the paper

I found **no stop-loss** in the paper.

### 3b. QuantForge 2% safety stop (not from the paper)

The loss from the entry price may cost at most 2% of total capital. It is added as a separate variant after you approve the base spec. For a short position the stop sits above the entry price.

`stop distance from entry = 0.02 / position weight`

Examples for one contract in a 58-contract portfolio (calculated for this review):

| Contract's annual volatility | Position weight (notional) | Stop distance from entry |
|---|---|---|
| 2% (short-term bond) | 34.5% | 5.8% |
| 10% | 6.9% | 29% |
| 20% | 3.4% | 58% |
| 40% | 1.7% | No stop needed: the position is under 2% of capital |

- [ ] Accept: the safety stop mainly affects low-volatility contracts

## 4. GENERAL MARKET TREND required for trading

**I found no market filter.** Each contract is traded on the sign of its own past return, whatever the overall market is doing. The paper reports that the strategy did best in extreme up and down markets (p.21–22). That is an observed result, not a condition for trading.

- [ ] Verified against the paper

## 5. POSITION SIZE (p.13–19)

**Per contract** `[sizing_3]` (p.18, stated in the text):

$$\text{position size} = \frac{40\%}{\sigma_{t-1}}$$

**Return of one contract** (p.18, equation 5), as printed:

$$r^{TSMOM,s}_{t,t+1} = \text{sign}\left(r^{s}_{t-12,t}\right)\frac{40\%}{\sigma^{s}_{t}}\,r^{s}_{t,t+1}$$

**Portfolio** `[portfolio_3]` (p.19), as printed: the equal-weighted average over the $S_t$ contracts available at that time.

$$r^{TSMOM}_{t,t+1} = \frac{1}{S_t}\sum_{s=1}^{S_t}\text{sign}\left(r^{s}_{t-12,t}\right)\frac{40\%}{\sigma^{s}_{t}}\,r^{s}_{t,t+1}$$

**Volatility estimate** `[var_1, var_2, var_3]` (p.13, equation 1), as printed:

$$\sigma_t^2 = 261\cdot\sum_{i=0}^{\infty}(1-\delta)\,\delta^{i}\left(r_{t-1-i}-\bar{r}_t\right)^2$$

- $\delta$ is set so the centre of mass of the weights is 60 days (p.13):

$$\sum_{i=0}^{\infty}(1-\delta)\,\delta^{i}\,i = \frac{\delta}{1-\delta} = 60 \text{ days}$$

- This gives $\delta \approx 0.9836$ (calculated for this review)
- 261 converts to an annual figure
- $\bar{r}_t$ is the exponentially weighted average return, computed the same way

Note that the text sizes positions with $\sigma_{t-1}$, while the two return formulas use $\sigma_t$ (question 1 in section 7).

The paper reports the resulting portfolio has about 12% annual volatility (p.18).

- [ ] Verified against the paper

## 6. Costs and reported results

I found no transaction cost, slippage or roll cost applied to the strategy. Results are gross.

| Result | Value | Page |
|---|---|---|
| Annual volatility, 1985–2009 | 12% | 18 |
| Contracts with a positive strategy return | 58 of 58 (52 significant at 5%) | 18–19 |
| Alpha vs. MSCI World, SMB, HML, UMD | 1.58% per month | 19 |
| Sharpe ratio on earlier data, 1966–1985 | 1.1 | 21 |

## 7. Open questions (your decisions)

| # | Question | Suggested choice | Your decision |
|---|---|---|---|
| 1 | **The paper is inconsistent.** The text sizes with σ(t−1) (p.14, p.18), but the return formulas use σ(t) (p.18–19). | Use σ(t−1), the more cautious reading | **Use σ(t−1)** (decided 2026-12-02) |
| 2 | I found no cap on total leverage. Low-volatility contracts get large positions. | Report gross exposure first, then choose a cap | **Accepted** (2026-12-02) |
| 3 | A past return of exactly zero has no stated action. | Stay flat | **Accepted** (2026-12-02) |
| 4 | Transaction and roll costs are not given. | Choose rates per asset class; report with and without | **Accepted** (2026-12-02) |
| 5 | The fill price at month end is not stated. | Month-end close, and separately the next day's close | **Accepted** (2026-12-02) |
| 6 | For the 2% stop: is the "entry price" the price when the position first opened, or reset each month? | Price when the current long or short run began | **Accepted** (2026-12-02) |

The suggested choices are mine, not the paper's.

## 8. Corrections made by hand in version 2

The model's version 1 had these errors, checked against the PDF pages.

| Rule | Version 1 | Version 2 | Page |
|---|---|---|---|
| `var_2` | Centre of mass 6 days | **60 days** | 13 |
| `var_1` | Return index r(t−i) | **r(t−1−i)** | 13 |
| `entry_2` | Garbled regression formula | Formula removed | 15 |
| `portfolio_3` | No formula | Diversified return formula added | 19 |
| Reported results | Volatility missing | 12% added | 18 |
| Modifications | 3 listed | Removed: they are analysis | — |
| `var_1`–`var_3` | Filed under backtesting | Moved to position sizing | — |

- [ ] I checked `var_1` and `var_2` against p.13 myself

I checked the main rules and these formulas, **not every line of the spec**. The long contract lists and the correlation figures in particular need your check.

## 9. Spec entries that are not trading rules

- `reg_1`, `reg_2`, `strategy_5` and the `variant_*` rules describe the paper's analysis and robustness tests
- `universe_8`: the far-contract series is a robustness test only
- `sizing_1`, `sizing_2`: general statements; `sizing_3` is the rule

## 10. What a backtest needs

- Daily price history for the 58 contracts, with a rule for rolling from one futures contract to the next (p.10)
- A risk-free rate where excess returns must be computed
- A testing engine that handles short positions and monthly rebalancing

## 11. Verdict

- [x] Approved as version 3 (Claude, delegated, 2026-12-03). Version 3 adds missing subscripts to the two regression formulas; no trading rule changed.

Notes:

