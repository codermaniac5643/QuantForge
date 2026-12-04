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
