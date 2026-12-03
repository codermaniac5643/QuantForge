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
| `rate_conversion` (`simple`, `compound`) | With an annual cash rate, such as `fred_tbill3m_monthly` (Faber). The rate is on a discount basis and is not converted to a yield |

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
| `faber` | monthly | (compound return - T-bill return of the same period) / volatility |

Faber p.34 labels its Sharpe "5.41%", the 1973-2012 cash rate, but its 2006-2012 figures only fit that period's rate (about 1.56% in the FRED data; 5.43% for 1973-2012).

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

## M25: Faber on ETFs (2026-12-03)

**A stand-in test, not a reproduction:** SPY, EFA, IEF, GSG, VNQ from Yahoo Finance (the user's choice) instead of the paper's indexes, 2007-04 (first month all five have a 10-month average) to 2026-11. Costs 0.10%, `missing_bars=skip`, `held_without_price=hold`. Experiments `backtest_experiments/faber_etf*.json`.

| | Yearly return | Volatility | Sharpe | Worst drawdown |
|---|---|---|---|---|
| Timing, month-end fill, no costs | 5.01% | 6.74% | 0.52 | 10.5% |
| Timing, month-end fill, 0.10% | 4.79% | 6.76% | 0.48 | 10.8% |
| Timing, next-day fill, 0.10% | 4.02% | 6.81% | 0.36 | 12.2% |
| With 2% / 2.5% stop, month-end fill, 0.10% | 4.85% | 6.65% | 0.50 | 10.2% |
| With 2% / 2.5% stop, next-day fill, 0.10% | 4.17% | 6.71% | 0.39 | 11.2% |
| Buy and hold, same five, rebalanced monthly, 0.10% | 5.12% | 12.70% | 0.28 | 46.6% |
| SPY bought and held | 10.48% | 15.42% | 0.58 | 50.7% |

The two benchmark rows come from a one-off script using the same engine and convention.

- The stop variant closed 98 positions: 90 by the paper's exit, 6 by the 2.5% emergency level, 2 by exit rule and 2% level together.
- Cash rate conversion `simple` against `compound`: 4.79% against 4.78%.
- 2007-04 to 2012-12: timing 3.63% (Sharpe 0.34, drawdown 10.8%) against holding 1.97% (0.07, 46.6%). The paper's 2006-2012 figures are 6.01% against 3.94%, on other data and including 2006.
- Since 2013: timing 5.27% (0.57, 5.7%), holding 6.44% (0.44, 20.7%), SPY 14.38% (0.89, 23.9%).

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

