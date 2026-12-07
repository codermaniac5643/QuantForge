# Backtest Runs and Reports

Code: `src/quantforge/backtesting/runner.py`, `assemble.py`, `metrics.py`, `report.py`. Built in M24.

```bash
quantforge backtest run backtest_contracts/<contract>.json --config <experiment>.json --costs <profile>
quantforge backtest report <run_id>
quantforge backtest compare <run_id>
```

## Experiment file

Every `<...>` is the user's choice or a fact about the run; nothing is filled in for them. `cost_profile` is not allowed in the file: `--costs` is required on every run.

```json
{
  "experiment_id": "century_base",
  "contract_id": "century_industry_trends",
  "datasets": {"french_48_industries": "<data set id>", "tbill_1m": "<data set id>"},
  "start": "1926-07-01",
  "end": "2024-03-31",
  "starting_capital": "<amount>",
  "currency": "USD",
  "metric_convention": "century",
  "data_fidelity": "<paper_source | proxy>",
  "missing_bars": "<skip | restart>",
  "held_without_price": "<hold | close_at_last_price>",
  "stop_start": "<signal_bar | fill_bar>"
}
```

| Setting | Needed |
|---|---|
| `datasets` | One entry for the universe group, or one per fixed asset, plus one per cash rate the contract names |
| `fill_mode` | Optional; omitted means the contract's timing |
| `stop_start` | With a trailing stop (signal-close runs are paired with a next-close run) |
| `rate_conversion` (`simple`, `compound`) | With an annual cash rate, such as `fred_india_3m` |

## Cost profiles

In `config/backtest.json`. Defined so far: `per_trade_0_10pct` (0.10% of traded value; the user's choice for M26, a suggested level rather than a published rate).

```json
"cost_profiles": {
  "<name>": {"model": "percent", "params": {"rate": 0.0005}, "source": "<where the rate came from>"}
}
```

(The rate above only shows the format.)

## What a run does

1. Refuses unless the contract is `READY` against an approved spec and every data set passes its checks.
2. Simulates with the paper's cost assumption and with the chosen profile. A signal-close run is repeated with next-close fills.
3. Writes `backtest_results/<experiment_id>_<fingerprint>/` and a `backtest_runs` row. The fingerprint covers contract, experiment, data hashes, cost profile, metric convention and engine version. The same inputs give identical files; an existing run is not overwritten.

| File | Content |
|---|---|
| `report.md`, `metrics.json` | Figures, comparison, choices, warnings, yearly returns |
| `trades.parquet`, `round_trips.parquet` | Every order; one line per position from buy to final sale |
| `equity.parquet`, `positions.parquet` | Equity, cash, costs, interest per case; daily weights (your costs) |
| `diagnostics.parquet`, `exposure.parquet` | Rejected orders and other events; invested weight wanted and ordered |
| `contract.json`, `config.json` | Exact inputs |

A daily strategy on 48 assets over a century writes about 120 MB, mostly trades.

## Comparison with the paper

The contract's `paper_results` are checked against the spec's reported results. A figure is judged only when the run has the base contract, the paper's own data (`data_fidelity`), the paper's timing and exactly its months; otherwise it reads `not comparable` with the reason. The judged run is the one with the paper's costs. Tolerances belong to the metric convention; only Century has them (approved plan, section 8).

## Metric conventions

| Name | Returns | Sharpe |
|---|---|---|
| `century` | daily, 252 a year | mean return / volatility (inferred: reproduces the paper's own figures) |
| `monthly_excess` | monthly | (compound return - cash return of the same period) / volatility |

## Stops that sell on touch

A contract with `touch_risk` also needs `open_data` and `low_data` in the experiment: daily open and low prices, adjusted like the close. Industry returns have neither, so such a contract cannot run on them.

## M26: Century reproduction (2026-12-03)

Run `century_reproduction_ed78e124c3e8`, experiment `backtest_experiments/century_reproduction.json`, costs `per_trade_0_10pct`. 1926-07 to 2024-03; `missing_bars=skip`, `held_without_price=hold`, `stop_start=fill_bar` (the user's choices).

| | Paper | Same-day fill, no costs | Same-day, 0.10% | Next-day, no costs | Next-day, 0.10% |
|---|---|---|---|---|---|
| Yearly return | 18.2% | 18.25% PASS | 15.04% | 16.67% | 13.49% |
| Volatility | 12.6% | 12.71% | 12.75% | 12.93% | 12.94% |
| Sharpe | 1.39 | 1.38 PASS | 1.16 | 1.26 | 1.04 |
| Worst drawdown | 33% | 33.41% PASS | 35.44% | 30.91% | 34.68% |

**Phase gate: passed.** The three tolerances are met, and a third breakout strategy runs from a contract alone (`test_a_third_breakout_strategy_needs_only_a_contract`).

**Not run:** the 2% default-risk variant. Its 2.5% touch level needs daily open and low prices. In the base run the 2% level would typically sit about 70% below the buy price (14,820 purchases; 143 had it within 20%).

Sub-periods, sliced from the same run: from 2005 the no-cost same-day run returned 9.11% with Sharpe 0.71 (paper's section 6 table for the industry portfolio, 2005-2024: 9.1% and 0.71; drawdown 22.5% against 24%); with 0.10% costs 6.51% and 0.53; next-day with costs 6.44% and 0.52. From 2015: 7.93% without costs, 4.37% next-day with costs.

## Century rules on NSE sector indices (2026-12-03)

**Not a reproduction:** another market, 8 indices instead of 48, price indices without dividends, January 2012 to October 2026. Contracts `century_india_sectors` and `century_india_sectors_default_risk`; experiments `century_india`, `century_india_compound`, `century_india_default_risk`. Indices: Bank, IT, FMCG, Pharma, Auto, Metal, Media, Realty. Cash earns India's 3-month interbank rate and borrowing pays 3 points more (user's choice). Costs 0.10% per trade (`per_trade_0_10pct`).

| | Yearly return | Volatility | Sharpe (as the paper: no cash rate) | Worst drawdown |
|---|---|---|---|---|
| Same-day fill, no costs | 14.04% | 12.90% | 1.08 | 21.7% |
| Same-day fill, 0.10% | 11.46% | 12.94% | 0.90 | 23.7% |
| Next-day fill, no costs | 13.12% | 13.22% | 1.00 | 22.9% |
| Next-day fill, 0.10% | 10.55% | 13.23% | 0.83 | 24.9% |
| With default stop, same-day, 0.10% | 11.46% | 12.94% | 0.90 | 23.7% |
| With default stop, next-day, 0.10% | 10.50% | 13.24% | 0.82 | 24.9% |
| Nifty 50 price index, held, no costs | 11.64% | 15.99% | 0.77 | 38.4% |
| The 8 indices equally weighted, rebalanced daily, no costs | 12.61% | 16.77% | 0.79 | 46.0% |
| Cash at the interbank rate | 6.69% | | | |

| Period (same-day, 0.10%) | Strategy | Nifty 50 |
|---|---|---|
| 2012-2019 | 10.3%, drawdown 23.6% | 13.1%, drawdown 22.5% |
| 2020-2026 | 12.8%, drawdown 22.8% | 9.9%, drawdown 38.4% |

- 380 closed positions, 39% winners; average winner +15.0%, average loser -3.4%.
- Invested 91% on average, up to 200%; above 100% on 46% of days. Largest single position 64% of capital. Traded 23 times capital a year.
- The default stop did not fire with same-day fills and fired once with next-day fills.
- Compound instead of simple rate conversion: 11.49% against 11.46%.
- 2025 (-3.4%) and 2026 to October (-7.6%) lost money.
- Return above cash divided by volatility (computed outside the report, from yearly returns): strategy about 0.37 (0.29 next-day), Nifty 50 about 0.31.
- Benchmark rows were computed with a one-off script using the engine's metric function.
- The indices cannot be bought; fills, tracking error and the cost of the tradable product are not modelled. The sectors were chosen in 2026 with the history known.


## Century: further figures against the paper (2026-12-04)

From run `century_reproduction_ed78e124c3e8`, same-day fill, no costs. Computed with one-off scripts; no pass limits were set in advance.

| Figure | Paper | Backtest |
|---|---|---|
| Alpha / beta against the market (daily excess returns) | 10.9% / 0.475 | 11.0% / 0.473 |
| Beta in up / down market years (yearly regression) | 1.16 / 0.31 | 1.18 / 0.31 |
| Sortino ratio | 1.66 | 1.66 (one of two common formulas) |
| Winning days / months / years | 59% / 56% / 82% | 58% / 56% / 82% |
| Worst day (26 Sep 1955) / best day (7 Nov 1940) | -12.0% / 5.4% | -11.8% / 5.0% |
| Signals | 29,687 | about 29,600 |
| Trade duration | 52.3 days | 51.6 trading days |
| Highest 1-year average exposure | 195% | 196% |
| **Lowest 1-year average exposure** | 18% | 23% |
| **Worst year** | about -15% | -11.7% (calendar year) |
| **Average return per trade** | 5.8% | 4.0% price move; 5.3% weighted by starting position size (the paper's formula is not confirmed) |

The three rows in bold are not explained.

## Beat the Market on NIFTYBEES (2026-12-04)

**Not a reproduction:** an Indian index ETF in place of SPY, February 2022 to December 2026, with the user's data and rule choices ([review](../reviews/intraday_momentum_review.md)). Contracts `beat_the_market_niftybees` and `..._default_risk`; experiments `btm_niftybees*`; engine `intraday.py` (long and short, flat at the close).

Filled at the decision price, leverage up to 4x:

| Cost per side | Yearly return | Worst drawdown | Sharpe |
|---|---|---|---|
| None | 17.05% | 14.3% | 1.11 |
| US-level estimate, 0.0025% | 12.51% | 17.8% | 0.85 |
| India, charges only, 0.019% | -13.39% | 56.2% | -0.85 |
| **India, charges and slippage, 0.025%** | **-21.26%** | **71.6%** | **-1.45** |
| Placeholder, 0.10% | -76.02% | 99.9% | -7.50 |
| Buy and hold NIFTYBEES | 9.85% | 15.3% | 0.83 |

- India cost, one minute later: -23.51%. At 1x leverage: -8.21% (same-day), -9.11% (a minute later). With the default 2% stop: -21.28%.
- With US-level cost at 1x: 2.95% a year.
- 1,205 positions, about one a day; 37% winners before costs. Break-even is roughly 0.01% per side.
- A separate script that uses no engine code gives the same position count and final equity to the rupee for the 4x same-day case at no cost, 0.0025%, 0.025% and 0.10%.

### How the cost figures were chosen

Chosen by Claude on the user's delegation. India (Zerodha, intraday, NSE): brokerage Rs 20 or 0.03% per order, whichever is lower; STT 0.025% on sells ([ETF article](https://support.zerodha.com/category/account-opening/resident-individual/ri-charges/articles/stt-etfs)); exchange 0.00307%; SEBI Rs 10 per crore; stamp 0.003% on buys; GST 18% ([charges](https://zerodha.com/charges)). Averaged over a buy and a sell: about 0.019% per side. Slippage about 0.006%: half of a Rs 0.03 spread quoted by [INDmoney](https://www.indmoney.com/blog/mutual-funds/nifty-bees-or-nifty-50-index-fund) (one example; market impact of large orders not modelled). US: [IBKR commissions](https://www.interactivebrokers.com/en/pricing/commissions-home.php) and the [SEC fee](https://www.finra.org/rules-guidance/notices/information-notice-20260317); the share price near 600 dollars is an assumption and the FINRA trading fee is not included.

Not verified: that a broker allows 4x intraday leverage and intraday short selling on this ETF.

## Century sectors under the testing protocol (2026-12-04)

Experiment `century_india_protocol`: the same eight sectors and settings as above, **2012-2022 only**, ₹10,00,000, Dhan delivery costs. A demonstration of the method: the years after 2022 had already been seen, and sector indices cannot be bought.

| | Yearly return | Worst drawdown | Sharpe |
|---|---|---|---|
| No costs | 14.30% | 21.7% | 1.10 |
| Dhan delivery, same-day fill | 9.69% | 25.2% | 0.78 |
| Dhan delivery, next-day fill | 8.89% | 26.6% | 0.71 |
| Dhan costs doubled | 4.98% | 29.0% | 0.44 |
| Nifty 50 total return | 14.88% | 38.3% | 0.90 |

Verdict against the pass marks (total-return benchmark, from 2026-12-04): drawdown passes; return, Sharpe and return/drawdown (0.38 against 0.39) **fail**. The sector indices leave dividends out and the benchmark includes them. Costs take about 4.6 points a year, because the rule resizes positions daily.

## Preview, not an engine run: momentum on Nifty 50 stocks, design period (2026-12-05)

**Exploratory.** Rules suggested by the agent and accepted by the user, not from an approved paper; computed by a one-off script, not the engine, and **not in the trial log**. Two variants were tried (with and without the market filter); count them as trials.

Rules: members on each date; rank by return from 12 months ago to 1 month ago; top 10 in equal amounts; monthly, filled at the next day's close; filter: all cash when the Nifty 50 is below its 200-day average at month end; Dhan delivery costs, ₹10 lakh, no cash interest. February 2011 to December 2018. Stock prices leave out dividends.

| | Yearly return | Worst drawdown | Sharpe |
|---|---|---|---|
| With filter | 5.55% | 20.4% | 0.46 |
| Without filter | 10.50% | 23.5% | 0.67 |
| Without filter, no costs | 11.83% | 22.7% | 0.74 |
| Without filter, costs doubled | 9.19% | 24.3% | 0.60 |
| Nifty 50 total return | 10.76% | 22.4% | 0.74 |
| All members, equal weight, price only, no costs | 7.56% | 26.1% | 0.52 |

Turnover about 6.6 times capital a year. Two rights notices were not read (Bajaj Finance 2013, Tata Steel 2018) and left unadjusted.

## Preview, not an engine run: momentum on the 200 most traded stocks, design period (2026-12-05)

**Exploratory**, same limits as the Nifty 50 preview: one-off script, not from an approved paper, not in the trial log. Two variants, run after the Nifty 50 preview (four variants tried so far across the two).

Same rules as above, on the 200 shares with the highest average daily traded value over the past 6 months (funds excluded by name; 501 shares passed through). Added: dividends read from notices and reinvested; shares under ₹20 skipped; position under 1% of a share's daily value (never binding); no buying a share locked up or selling one locked down, retried for up to 5 days. February 2011 to December 2018.

| | Yearly return | Volatility | Worst drawdown | Sharpe |
|---|---|---|---|---|
| No filter, slippage 0.05% | 18.70% | 25.8% | 45.3% | 0.79 |
| No filter, slippage 0.20% | 17.16% | 25.8% | 45.9% | 0.74 |
| No filter, no costs | 20.45% | 25.9% | 44.7% | 0.85 |
| With market filter, 0.05% | 10.19% | 21.5% | 41.4% | 0.56 |
| Nifty 200 total return | 11.36% | 15.3% | 24.0% | 0.78 |
| Nifty 50 total return | 10.76% | 15.4% | 22.4% | 0.74 |
| Universe equal weight, no costs | 7.47% | 20.0% | 37.4% | 0.46 |

Behind the Nifty 200 in 2013, 2015, 2016 and 2018; far ahead in 2012, 2014 and 2017. Drawdown **fails** the 35% limit.

Data: 214 splits and bonuses confirmed, 27 small or rights adjustments, 5 not confirmed, 20 unread, 283 unexplained moves over 20% across all 501 shares. Two such moves fell on held shares (Philips Carbon +21%, Wockhardt -20%); one unread rights notice did (Dhani 2018). 3,960 dividends read; 754 notices give no amount (return understated); 3 over 20% of the price skipped. The dividend yield read for Nifty 50 members is 1.2% to 2.1% a year.

## Preview: volatility-scaled momentum, 200 stocks (2026-12-05)

**Exploratory**, same limits as above; the fifth variant tried. One version only: invested share = 15% / (volatility of the unscaled strategy over the past 126 days), capped at 100%, set monthly; idle cash earns nothing. 2 September 2011 to 31 December 2018 (six months of history needed), ₹10 lakh.

| | Yearly return | Volatility | Worst drawdown | Sharpe | ₹10 lakh became |
|---|---|---|---|---|---|
| Scaled, slippage 0.05% | 10.76% | 15.9% | 37.1% | 0.72 | ₹20.9 lakh |
| Scaled, slippage 0.20% | 9.79% | 15.9% | 37.7% | 0.67 | ₹19.6 lakh |
| Scaled, no costs | 11.90% | 15.9% | 36.5% | 0.79 | ₹22.5 lakh |
| Unscaled, same period, 0.05% | 16.69% | 25.4% | 45.3% | 0.74 | ₹30.4 lakh |
| Nifty 200 total return | 13.26% | 15.0% | 20.6% | 0.90 | ₹24.5 lakh |
| Nifty 50 total return | 12.66% | 15.0% | 21.7% | 0.87 | ₹23.6 lakh |

**Fails all four pass marks.** Invested 63% on average. The worst fall ran from December 2012 to August 2013.

## NSE factor indices, design period 2010-2018 (2026-12-05)

Official total-return indices from NSE Indices, not QuantForge strategies. Index figures: **no trading costs, fund fees or taxes**. ₹10 lakh at 4 January 2010.

| | Yearly return | Volatility | Worst drawdown | Sharpe | Return/drawdown | ₹10 lakh became |
|---|---|---|---|---|---|---|
| Nifty 200 (benchmark) | 10.02% | 15.4% | 30.5% | 0.70 | 0.33 | ₹23.3 lakh |
| Nifty 50 | 9.95% | 15.5% | 27.2% | 0.69 | 0.37 | ₹23.2 lakh |
| Nifty200 Momentum 30 | 18.13% | 16.5% | 25.2% | 1.09 | 0.72 | ₹43.7 lakh |
| Nifty100 Low Volatility 30 | 14.60% | 12.5% | 15.0% | 1.15 | 0.98 | ₹33.4 lakh |
| Nifty200 Quality 30 | 15.90% | 12.7% | 15.5% | 1.22 | 1.02 | ₹37.0 lakh |
| Nifty Alpha Low-Volatility 30 | 19.88% | 12.2% | 16.8% | 1.55 | 1.18 | ₹49.8 lakh |
| Half momentum, half low volatility, rebalanced monthly (computed here) | 16.45% | 14.0% | 20.1% | 1.16 | 0.82 | ₹38.5 lakh |

**Hindsight:** these years were calculated after the fact for indices launched later. The NSE factsheet dates the Momentum 30 launch to 25 August 2020; the other launch dates were not checked. Index designers choose rules knowing the history.

Datasets: `nifty200_momentum_30_total_return_20261205` and its three companions.

### Validation period 2019-2022 (checked 2026-12-05)

Same indices, no costs, fees or taxes. ₹10 lakh at the last close of 2018.

| | Yearly return | Worst drawdown | Sharpe | Return/drawdown | ₹10 lakh became | Pass marks met (of 4) |
|---|---|---|---|---|---|---|
| Nifty 200 (benchmark) | 15.06% | 38.0% | 0.80 | 0.40 | ₹17.4 lakh | |
| Nifty 50 | 15.25% | 38.3% | 0.79 | 0.40 | ₹17.5 lakh | |
| Nifty200 Momentum 30 | 18.14% | 34.0% | 0.87 | 0.53 | ₹19.3 lakh | 4 |
| Half momentum, half low volatility | 16.08% | 31.5% | 0.88 | 0.51 | ₹18.0 lakh | 4 |
| Nifty100 Low Volatility 30 | 13.68% | 30.6% | 0.83 | 0.45 | ₹16.6 lakh | 3 |
| Nifty200 Quality 30 | 12.82% | 29.1% | 0.77 | 0.44 | ₹16.1 lakh | 2 |
| Nifty Alpha Low-Volatility 30 | 11.66% | 31.0% | 0.70 | 0.38 | ₹15.4 lakh | 1 |

Alpha Low-Volatility 30, the best in 2010-2018, was the weakest here. The 2023-2026 final period has not been looked at for these indices.

## Momentum 30 rebuild, June 2011 to December 2022 (run 2026-12-05)

Our rebuild of the Nifty200 Momentum 30 rules on the 200 most traded stocks ([rules and stand-ins](../reviews/momentum30_method_review.md)). Starting capital ₹10,00,000. Price only: no dividends. Idle cash earns nothing. 2023 onwards has not been run.

| | Yearly return | Worst drawdown | Sharpe | ₹10 lakh became |
|---|---|---|---|---|
| Rebuild, Dhan costs | 13.90% | 35.62% | 0.77 | ₹43.6 lakh |
| Rebuild, doubled Dhan costs | 13.43% | 35.72% | 0.75 | ₹41.6 lakh |
| Rebuild, no costs | 14.33% | 35.69% | 0.79 | ₹45.5 lakh |
| Rebuild with equal weights, Dhan costs | 14.12% | 35.83% | 0.78 | ₹44.5 lakh |
| Nifty 200 with dividends | 12.61% | 38.03% | 0.78 | ₹38.3 lakh |
| Official Momentum 30 with dividends, no costs | 19.44% | 33.96% | 1.06 | ₹74.5 lakh |

**Pass marks against Nifty 200 (Dhan costs, normal and doubled):** return PASS, return / drawdown PASS, drawdown within 35% FAIL, Sharpe above benchmark FAIL.

**Closeness to the official index:** daily returns correlate 0.969 (mark: above 0.90, met). Yearly returns differ by more than 3 points in 2012, 2013, 2014, 2016 and 2017 (largest: 2014, 23.1% against 49.6%), so that mark is not met. The comparison is against the total-return index; the official price-only history has not been fetched.

Runs `momentum30_rebuild_2011_2022_759cc3b5b221` and `..._6045e3d63485`. Their lists of unexplained moves wrongly include dates after 2022 (fixed afterwards; no figure is affected).

## Final period, 2023 to December 2026: set out before running (2026-12-05)

Owner's instruction: run it, with costs chosen by the agent. Costs: `india_dhan_delivery`, and `india_dhan_delivery_double` as a stress test. Both strategies run continuously from their earlier start date, so holdings carry into 2023; the verdict is on the figures from the end of 2022 to the last day.

| Strategy | Experiment | Benchmark | Is 2023-2026 unseen? |
|---|---|---|---|
| Momentum 30 rebuild | `momentum30_rebuild_final` | Nifty 200 with dividends | Yes. Only data checks and a few single-day price moves in held shares had been seen |
| Sector breakout (Century, India) | `century_india_final` | Nifty 50 with dividends | **No.** It was run over 2012 to October 2026 at 0.10% costs before the testing protocol |

Pass marks, on the 2023-2026 figures: worst drawdown within 35%; yearly return, Sharpe ratio and return / drawdown each above the benchmark. Nothing is changed and rerun after seeing them.

## Final period results (run 2026-12-05)

₹10,00,000 at the end of 2022. Momentum runs to 4 December 2026. The sector breakout runs to 30 October 2026: the first attempt stopped, showing no figures, because the interest-rate data has nothing after October, so its end date was moved to 31 October (a freeze does not fix dates).

| | Yearly return | Worst drawdown | Sharpe | Return / drawdown | ₹10 lakh became | Pass marks |
|---|---|---|---|---|---|---|
| Momentum rebuild, Dhan costs | 14.70% | 33.19% | 0.78 | 0.44 | ₹17.0 lakh | 2 of 4 |
| Momentum rebuild, doubled costs | 14.27% | 33.35% | 0.76 | 0.43 | ₹16.7 lakh | 2 of 4 |
| Nifty 200 with dividends | 12.67% | 17.80% | 0.95 | 0.71 | ₹15.8 lakh | |
| Sector breakout, Dhan costs (not unseen) | 8.57% | 25.00% | 0.71 | 0.34 | ₹13.6 lakh | 3 of 4 |
| Sector breakout, doubled costs (not unseen) | 3.64% | 31.33% | 0.34 | 0.12 | ₹11.4 lakh | 1 of 4 |
| Nifty 50 with dividends | 7.90% | 15.43% | 0.66 | 0.51 | ₹13.3 lakh | |

**Verdict: neither strategy passed.**

- Momentum beat the Nifty 200 on return and stayed within 35% drawdown, but fell almost twice as far as the index, so it fails Sharpe and return / drawdown. Yearly, against the Nifty 200: 2023 48.1% / 24.7%, 2024 17.5% / 14.7%, 2025 -1.8% / 9.6%, 2026 -0.7% / 1.1%.
- The sector breakout's edge rests on 2023 (53.5% against 21.3%). It then returned 2.5%, -5.1% and -8.8%, and doubling costs removes the edge.

This period has now been seen for both. Any later change to either strategy cannot be tested on it as unseen data.

Runs: `momentum30_rebuild_final_9043b70ac314`, `..._f5057635ae47`, `century_india_final_6e7c239bc4bc`, `..._7970e2f1103e`. Freezes are in `research_log/freezes.jsonl`.

## Low volatility and the half-and-half mix, 2011-2022 (run 2026-12-06)

Set out beforehand in [the rule review](../reviews/lowvol30_method_review.md). Starting capital ₹10,00,000, price only (dividends left out), idle cash earns nothing. 2023 onwards not run. Benchmark: Nifty 200 with dividends.

| | Yearly return | Worst drawdown | Sharpe | Return / drawdown | ₹10 lakh became | Pass marks |
|---|---|---|---|---|---|---|
| Low Volatility 30 rebuild, Dhan costs (from March 2011) | 10.73% | 34.31% | 0.75 | 0.31 | ₹32.5 lakh | 1 of 4 |
| Low volatility, doubled costs | 10.56% | 34.42% | 0.74 | 0.31 | ₹31.9 lakh | 1 of 4 |
| Nifty 200 with dividends (from March 2011) | 12.13% | 38.03% | 0.76 | 0.32 | ₹37.5 lakh | |
| **Mix, Dhan costs** (from June 2011) | 12.28% | 32.76% | 0.79 | 0.37 | **₹37.0 lakh** | 3 of 4 |
| Mix, doubled costs | 11.91% | 32.86% | 0.77 | 0.36 | ₹35.7 lakh | 2 of 4 |
| Momentum rebuild, Dhan costs (from June 2011) | 13.90% | 35.62% | 0.77 | 0.39 | ₹43.6 lakh | 2 of 4 |
| Nifty 200 with dividends (from June 2011) | 12.61% | 38.03% | 0.78 | 0.33 | ₹38.3 lakh | |

Rolling windows, Dhan costs, share of windows beating the Nifty 200 held for 1 / 3 / 5 years: low volatility 44% / 21% / 7%; mix 37% / 37% / 17%. (Momentum over its longer run to 2026: 59% / 71% / 81%; not the same dates.)

**Decision under the rule written beforehand:** neither candidate keeps its yearly return above the benchmark with doubled costs, so **neither goes to a final test**, and 2023-2026 was not run for them.

What the mix did achieve: the worst fall dropped from 35.6% to 32.8% and the Sharpe ratio rose, at the cost of about 1.6 points a year of return.

**Dividends decide this verdict.** The benchmark includes them and the strategies do not. On the Nifty 50, dividends were worth 1.4 points a year over the same dates (price index 10.66%, total return 12.02%). That is a rough size, not a result for these portfolios.

Runs: `lowvol30_rebuild_2011_2022_6007be95745b`, `..._45b3543c7270`, `mix_momentum_lowvol_2011_2022_f74c83f43234`, `..._96990dc54d10`.

## With dividends, 2011-2022 (run 2026-12-06)

The rule is in [the dividend review](../reviews/dividends_review.md), written before these runs. Dividends come from NSE's notices, are counted before tax and sit in cash until the next review. ₹10,00,000 from 30 June 2011 to 30 December 2022. Benchmark: Nifty 200 with dividends.

| | Yearly return | Worst drawdown | Sharpe | Return / drawdown | ₹10 lakh became | Dividends received | Pass marks |
|---|---|---|---|---|---|---|---|
| **Mix, Dhan costs** | 14.04% | 32.11% | 0.88 | 0.44 | **₹44.2 lakh** | ₹3.95 lakh | **4 of 4** |
| Mix, doubled costs | 13.70% | 32.18% | 0.87 | 0.43 | ₹42.7 lakh | ₹3.86 lakh | 4 of 4 |
| Momentum alone, Dhan costs | 15.32% | 35.49% | 0.84 | 0.43 | ₹50.1 lakh | ₹3.57 lakh | 3 of 4 |
| Momentum alone, doubled costs | 14.86% | 35.34% | 0.82 | 0.42 | ₹47.9 lakh | ₹3.46 lakh | 3 of 4 |
| Nifty 200 with dividends | 12.61% | 38.03% | 0.78 | 0.33 | ₹38.3 lakh | | |

By period, mix with Dhan costs: design 12.66% and 18.2% fall against the index's 11.31% and 22.5%; validation 16.69% and 32.1% against 15.08% and 38.0%.

Rolling windows, mix with Dhan costs, share of windows beating the Nifty 200: 1 year 54%, 3 years 78%, 5 years 91% (doubled costs: 49%, 70%, 82%). Momentum alone: 66%, 86%, 97%.

**Dividend check.** The traded-value-weighted dividend yield of the Nifty 50 members from the parsed notices averaged 1.48% a year over 2011-2025 against 1.35% for the gap between the index's total-return and price versions, and tracks it year by year. 1,939 dividends were counted for the Nifty 50 companies; 17 notices had no amount, 50 no ex-date, and 22 were merged as corrected ex-dates. The full lists are in the adjusted-prices reports.

**Decision under the rule written beforehand:** the mix meets every condition, so it **qualifies for a final test**. Momentum alone misses the 35% limit (35.49%) and its 2023-2026 was already run. No final test has been run yet. Caveat: half the mix is the momentum strategy, so the mix's 2023-2026 is not fully unseen.

Runs: `momentum30_rebuild_2011_2022_div_02a977e95146`, `..._4dd8f280315b`, `mix_momentum_lowvol_2011_2022_div_396ec6e5d948`, `..._a24630dea43e`.

## Final period for the mix: set out before running (2026-12-06)

Owner's instruction: freeze the half-and-half mix and run 2023 to 4 December 2026 once, with Dhan costs and doubled costs, accepting that half of it (the momentum strategy) was already seen. Dividends counted, before tax. Run continuously from June 2011 so holdings carry into 2023. Benchmark: Nifty 200 with dividends. Experiment `mix_momentum_lowvol_final_div`.

Pass marks, on the figures from the end of 2022 to the last day: worst drawdown within 35%; yearly return, Sharpe ratio and return / drawdown each above the benchmark's. Nothing is changed and rerun after seeing them.

## Final period for the mix: result (run 2026-12-06)

₹10,00,000 at the end of 2022, to 4 December 2026, dividends counted before tax, Nifty 200 with dividends as the benchmark.

| | Yearly return | Worst drawdown | Sharpe | Return / drawdown | ₹10 lakh became | Pass marks |
|---|---|---|---|---|---|---|
| **Mix, Dhan costs** | 16.30% | 22.84% | 1.06 | 0.714 | **₹17.9 lakh** | **4 of 4** |
| Mix, doubled costs | 16.02% | 22.96% | 1.04 | 0.698 | ₹17.7 lakh | 3 of 4 |
| Nifty 200 with dividends | 12.67% | 17.80% | 0.95 | 0.712 | ₹15.8 lakh | |

By calendar year, mix with Dhan costs against the index: 2023 40.3% / 24.7%, 2024 18.1% / 14.7%, 2025 6.4% / 9.6%, 2026 (to 4 December) 1.6% / 1.1%.

**Verdict under the marks written beforehand:** passes all four with Dhan costs; with doubled costs it misses return / drawdown (0.698 against 0.712).

Read it with care:
- The return / drawdown mark passes with Dhan costs by 0.002, which is a tie, not a win.
- The mix fell further than the index in this period (22.8% against 17.8%), though it stayed far inside 35%.
- The gain came from 2023 and 2024. In 2025 it trailed the index.
- Half the mix is the momentum strategy, whose 2023-2026 had already been seen, so this is not a fully unseen test.
- Over the whole run from June 2011 (₹10 lakh became ₹79.1 lakh with Dhan costs), the mix beat the Nifty 200 in 57% of 1-year, 83% of 3-year and 94% of 5-year windows.

Runs: `mix_momentum_lowvol_final_div_70217cf56581` (Dhan costs), `mix_momentum_lowvol_final_div_19dcec58bb5a` (doubled). Freezes are in `research_log/freezes.jsonl`. This period has now been seen for the mix.

## Mix with fills at the next day's open (run 2026-12-07)

Same rules, dividends and Dhan costs as the 2011-2022 mix run; only the fill changes. A diagnostic for the paper bot, logged as a trial. ₹10,00,000 from 30 June 2011 to 30 December 2022.

| | Yearly return | Worst drawdown | Sharpe | ₹10 lakh became |
|---|---|---|---|---|
| Fills at the review day's close | 14.04% | 32.11% | 0.88 | ₹44.2 lakh |
| **Fills at the next day's open** | 14.00% | 32.14% | 0.88 | **₹44.0 lakh** |

Run `mix_momentum_lowvol_2011_2022_div_nextopen_1b6afa8926e3`.
