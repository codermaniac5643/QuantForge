# Backtest Data

Code: `src/quantforge/backtesting/data/`. Sources and warning thresholds: `config/backtest.json`. Snapshots: `market_data/` (local, not in git).

```bash
quantforge backtest data fetch <source>
quantforge backtest data import <name> --asset <asset>=<file.csv> ... --date-column <col> --price-column <col> \
    --adjustment total_return|price --source "<where from>" [--date-format %Y-%m-%d]
quantforge backtest data list
quantforge backtest data check <dataset_id> [--contract backtest_contracts/<file>.json]
```

## Snapshots

`<source>_<YYYYMMDD>/` holds `data.parquet`, `manifest.json` and the downloaded bytes. A snapshot is never overwritten; loading refuses a file that no longer matches its hash. Returns and rates are decimals. A manifest states frequency, kind (`returns`, `levels`, `rate`), adjustment or rate basis, and survivorship.

## Your own price files

For stops that sell on touch add `--open-column` and `--low-column`, and say how they are adjusted: `--unadjusted-close-column <raw close>` (open and low are scaled by price / raw close) or `--open-low-adjusted`. This writes `<name>_open_<date>` and `<name>_low_<date>` beside the close data set. A low above the open or close refuses the run.

`import` takes one daily CSV per asset and reads only the date and price columns. You state what the price includes; it is not guessed. Asset names must match the contract's universe. Use daily files: a monthly file often dates a row at the start of the month it closes.

## Checks

Refused: duplicate, unordered or timezone-carrying dates; columns or range different from the manifest; non-numbers; infinite values; prices of zero or less; returns of -100% or less; a series with no values. A data set that cannot serve a contract (wrong adjustment, monthly data for daily bars, missing asset names, wrong number of series) is refused too.

Reported, not changed: calendar gaps, series that start late or stop early, holes, long unchanged runs, very large moves.

## Preparation

Nothing is filled unless asked: `forward_fill` has no default limit and returns a mask of filled bars. `price_index` builds prices from returns and marks holes, whose move is unknown. `month_end` drops an unfinished final month.

## Sources configured

| Source | Content | Used by |
|---|---|---|
| `french48_vw_daily` | 48 US industries, daily total returns, 1926 on | Century (the paper's own source) |
| `french_market_daily` | US market daily total return | Century benchmark |
| `french_tbill1m_daily` | 1-month bill, daily rate | Century cash and borrowing |
| `fred_tbill3m_monthly` | 3-month bill, monthly average, discount basis | Faber cash |

## First check against the paper (snapshot of 2026-12-03, CRSP 202609)

US market, 1926-07 to 2024-03, annualised on 252 days:

| | This data | Century paper |
|---|---|---|
| Compound annual return | 9.64% | 9.7% |
| Volatility | 17.12% | 17.1% |
| Mean return / volatility | 0.62 | 0.63 |
| Maximum drawdown | 84.1% | 84% |

This suggests the paper's conventions (252-day years; no risk-free rate in the Sharpe ratio: with it the figure is 0.45). Confirm them in M24 before relying on them. The data vintage is newer than the paper's, so small differences are expected.

## Faber on ETFs

The user chose (2026-12-03) to test Faber on ETFs instead of the paper's indexes, with daily prices from Yahoo Finance's chart service (unofficial; it may revise or withdraw data). Snapshots `faber_etf_20261203` (adjusted close), `faber_etf_open_20261203`, `faber_etf_low_20261203`. Such a run is a proxy test: it is not a reproduction of the paper's 1973-2012 results.

## Not covered yet

exchange holiday calendars (needed from M29 and M30), futures, single stocks, FX, inflation.
