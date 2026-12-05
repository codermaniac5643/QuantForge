# Rule Review: Nifty200 Momentum 30

| | |
|---|---|
| Source | NSE Indices, [Methodology Document for Equity Indices](https://www.niftyindices.com/Methodology/Method_NIFTY_Equity_Indices.pdf), edition of November 2026, section "18. Nifty200 Momentum 30" (PDF pages 194-197) |
| Also read | [Factsheet](https://www.niftyindices.com/Factsheet/Factsheet_Nifty200_Momentum30.pdf) of 30 November 2026: launched 25 August 2020, base date 1 April 2005 |
| Status | Rules written down by the agent on 2026-12-05; choices A-G accepted by the owner the same day. Spec version 1 `a8443b07-e39a-48f6-b5d5-4ebffa3e2704` (paper `1d2870c7-d5f6-42b9-8256-025d030294b2`), written by hand from pp.194-197 and approved 2026-12-05 by Claude on your delegation. It holds the method as written; the stand-ins below belong to the backtest contract. Engine not built. |

This is an index provider's rule book, not a research paper. It describes the method **as it stands in November 2026**; earlier versions of the rules may have differed.

## 1. Which stocks may be chosen (p.194-195)

- In the Nifty 200 at the review, or about to join it.
- Listed for at least one year.
- After a scheme of arrangement (demerger and the like), eligible only after twelve months of trading on the new basis.
- Available in the futures and options (F&O) segment on the effective date.

## 2. Score (p.195-196)

M is the rebalance month. Prices are those of the last trading day of the month named. Price return only: no dividends.

| Step | Rule |
|---|---|
| 12-month return | Price(M-1) / Price(M-13) - 1 |
| 6-month return | Price(M-1) / Price(M-7) - 1 |
| Volatility σ | Annualised standard deviation of the stock's daily log returns over one year |
| Momentum ratio | Return / σ, for 12 and for 6 months (the same σ) |
| Z score | (ratio - average of eligible stocks) / their standard deviation, for each horizon |
| Combined Z | 50% × 12-month Z + 50% × 6-month Z |
| Normalised score | 1 + Z if Z ≥ 0; 1 / (1 - Z) if Z < 0 |

## 3. Choosing the 30 (p.196)

- The 30 highest scores are selected.
- Buffer to cut turnover: stocks ranked in the top 15 must be included; current members ranked worse than 45 must be removed.

## 4. Weights (p.194, 196)

- Weight proportional to free-float market value × normalised score.
- Each stock capped at the lower of 5% and 5 times its weight by free-float market value alone.
- Capping applied at the half-yearly rebalance. The index is also screened quarterly against regulatory concentration limits for index funds.

## 5. When it changes (p.196-197)

- Rebalanced half-yearly, in June and December.
- A stock leaving the Nifty 200 leaves this index at the next review.
- Extra changes if a member leaves the Nifty 200 through a scheme of arrangement, delisting or suspension.

## 6. Gaps between this method and our data

| # | The method needs | We have | Effect |
|---|---|---|---|
| 1 | Nifty 200 members on each date | Not available. Decided 2026-12-05: the 200 most traded stocks | Different stocks at the margin |
| 2 | **Free-float market value** | **Not available** | The paper's weights and cap cannot be computed |
| 3 | F&O availability on each date | Downloaded for the review dates from NSE's daily F&O files | Without it, stocks the index excludes could be bought |
| 4 | The exact effective day in June and December | Not stated in this section | Must be chosen |
| 5 | How ranks 16-45 fill the remaining places | Only the two buffer limits are stated | Must be chosen |
| 6 | Quarterly concentration screening and ad-hoc replacements | Rules not given in full here | Left out or approximated |
| 7 | Rules as they were in earlier years | Only the current edition read | Our rebuild follows today's rules |

## 7. Decisions (agent's suggestions, all accepted by the owner, 2026-12-05)

| # | Question | Decision |
|---|---|---|
| A | How should this rule book enter the project? | Write the spec by hand from pages 194-197, reviewed and approved as before, marked as an index method. No paid run |
| B | Weights without free-float value (gap 2) | Weight by normalised score × 6-month average traded value, with the 5% cap. A stand-in for size. Also report equal weights |
| C | F&O requirement (gap 3) | Download NSE's daily F&O files and apply it |
| D | Effective day (gap 4) | Trade at the close of the last trading day of June and of December, scored on end-May and end-November prices |
| E | Buffer filling (gap 5) | After the top 15: keep current members ranked 16-45 by rank, then add the best-ranked others up to 30 |
| F | Screening and ad-hoc changes (gap 6) | Skip the quarterly screen; sell a delisted or demerging stock under our confirmed rules, replace at the next review |
| G | How close must the rebuild be to the official index? | On 2010-2022, yearly price return within 3 points and daily returns correlated above 0.90 |

## 8. What has to be built

| Item | State |
|---|---|
| Price tables and adjusted prices for all years | Done for 2010-2026; adjusted prices cover Nifty 50 members, the wider 200 not yet |
| Top-200 universe by date | Built (`backtesting/ranking.py`) |
| F&O list by date | Done: the 33 review dates, June 2010 to June 2026 (`data nse fno`) |
| Ranking engine: changing universe, half-yearly review, buffer, capped weights | Built; picks checked on 24 reviews, June 2011 to December 2022. Run 2011-2022 on 2026-12-05: [results](../spec/BACKTEST_RUNS.md), two of four pass marks failed |
| Score indicators (6 and 12-month return over volatility, Z score) | Built |
| Comparison with the official index | Benchmark data fetched; official price-index history still needed for a like-for-like check |

## 9. Honesty notes for the interview

- Most of the index's published history (2005 to August 2020) was calculated after the fact.
- We chose this method after seeing that its index did well in 2010-2018 and 2019-2022. Only 2023-2026, and live tracking, test that choice.
- A rebuild with stand-ins is our own strategy modelled on the index, not the index.
