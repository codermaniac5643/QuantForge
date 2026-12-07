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

## First check against the paper (snapshot of 2026-12-03, CRSP 202609)

US market, 1926-07 to 2024-03, annualised on 252 days:

| | This data | Century paper |
|---|---|---|
| Compound annual return | 9.64% | 9.7% |
| Volatility | 17.12% | 17.1% |
| Mean return / volatility | 0.62 | 0.63 |
| Maximum drawdown | 84.1% | 84% |

This suggests the paper's conventions (252-day years; no risk-free rate in the Sharpe ratio: with it the figure is 0.45). Confirm them in M24 before relying on them. The data vintage is newer than the paper's, so small differences are expected.

## NSE daily files (India)

Code: `data/nse.py`. Limits: `nse_bhavcopy` in `config/backtest.json`.

```bash
quantforge backtest data nse download --from 2010-01-01   # safe to stop and run again
quantforge backtest data nse status
quantforge backtest data nse build
```

Zips are kept under `market_data/nse/raw/`; `build` writes yearly price and corporate-action tables. Prices are **as traded**: not adjusted for splits, bonuses or demergers, and not yet usable by a backtest. Fail-safes, edge cases and next steps: [NSE data plan](../planning/NSE_DATA_PLAN.md).

## NSE index history (Upstox)

Code: `data/upstox.py`. Groups: `upstox_indices` in `config/backtest.json`. Each response is cached under `market_data/upstox/cache/`, so a stopped fetch carries on.

```bash
quantforge backtest data indices sector_indices       # 23 sector indices
quantforge backtest data indices benchmark_indices    # Nifty 50, Nifty Energy
```

Snapshots of 2026-12-03: `nse_sector_indices_20261203` (and `_open_`, `_low_`), `nse_benchmark_indices_20261203`. Price indices: dividends are not included. History before an index's launch may have been calculated afterwards.

| Finding | Detail |
|---|---|
| Repeated dates | Rows agreeing within 0.05% keep the later-stamped one; disputed dates are left missing (4 or 5 dates in 2015). Counts: `market_data/upstox/*_quality.json` |
| No daily range | Early history often has open = low = close. Real highs and lows start between 2003 (IT) and 2024 (MidSmall Healthcare), so a touch stop cannot be tested before then. Real from: Bank 2005-06; Realty 2010-07; Auto, Media, Metal 2011-10; FMCG, Pharma, PSU Bank 2011-01; Financial Services 2012-02; Private Bank 2016-03; Consumer Durables, Healthcare 2021-08; Oil and Gas 2022-10 |
| Short histories | Cement and REITs and Realty from 2026-05; Chemicals and Nifty500 Healthcare from 2025-11; the ex-bank and two MidSmall indices from 2024-12 |
| False move | Nifty IT falls 91% on 2004-05-28: looks like a change of index base. Not repaired |
| Unexplained | Nifty Metal rises 32% on 2006-11-21. Not repaired |

## One-minute bars (Upstox)

Code: `data/minutes.py`. Instruments: `upstox_minutes` in `config/backtest.json`.

```bash
quantforge backtest data minutes niftybees      # safe to stop and run again with the same end date
```

Writes `market_data/minute/<name>_<date>/` (`data.parquet` in long form, `manifest.json`, `quality.json`). The backtest engine does not read minute bars yet.

### NIFTYBEES, snapshot of 2026-12-04

455,369 bars, 1,220 days, 3 January 2022 to 3 December 2026. Every Nifty 50 trading day in the daily index data (to 2 December) is present.

| Finding | Detail |
|---|---|
| **Bad opening prices** | The 09:15 bar's open differs from its own close by more than 1% on 283 days (more than 2% on 121, more than 5% on 17; mostly 2022-2023). Example, 2022-01-17: opens 223.00, closes the minute at 197.20. Cause not confirmed. The stored data is not repaired. User's choice (2026-12-04) for the backtest: take the first minute's close as the day's open |
| Special sessions | Short days of 60 to 105 bars, such as 2022-10-24, 2023-11-12, 2024-03-02, 2024-05-18, 2024-11-01, 2025-10-21, 2026-11-08. User's choice: skip them in the backtest |
| Missing minutes | A few days short by 1 to 15 bars (2022-03-07, 2023-07-12, 2023-07-24, 2023-08-07, 2024-04-23) |
| No volume | 6 bars |
| Against the Nifty index | Daily return correlation 0.96; 5 days differ by more than 1% |

## Nifty 50 membership by date

`quantforge backtest data nse members` (after `nse build`) lists the shares flagged `IND_SEC = Y` in each day's price file. The files do not document the flag. Checked 2026-12-04: it matches NSE's current Nifty 50 list exactly on 30 November 2026; samples from 2010 to 2026 hold 50 shares (51 in mid-2016 and early 2017, with Tata Motors DVR); **5 January 2024 holds 49**, with LTIM unflagged. Dates with a count other than 50 or 51 are listed, never repaired.

## Nifty 50 total return (NSE Indices)

`quantforge backtest data total-return nifty_50` (code `data/niftyindices.py`). One year per request, cached, resumable; a refusal is not worked around. NSE Indices' terms of use have not been read.

Snapshot `nifty_50_total_return_20261204`: 4,198 days, 4 January 2010 to 3 December 2026. Its dates match the Upstox price index exactly (to 2 December), and it gains on the price index by 1.0% to 1.4% a year, as dividends should. On 2015-08-10, one of the disputed dates of the Upstox data, the two differ by almost 1%.

## Adjusted prices for index members

Code: `data/adjust.py`; settings and corrections: `nse_adjust` in `config/backtest.json`.

```bash
quantforge backtest data nse build      # after the download has finished
quantforge backtest data nse adjust
```

Writes `market_data/nse/adjusted/members.parquet` (adjusted and raw prices, factor, `break_after`) and `report.json`. Rules (user-confirmed treatments): splits and bonuses from NSE notices, applied only when the price confirms them; rights by theoretical ex-rights price; demergers and schemes are not estimated, the day before is marked for selling; renames follow NSE's symbol-change file; everything unreadable, unconfirmed or unexplained is listed. **Price series: dividends are not adjusted.** A rights notice gives the premium; the issue price is the premium plus the face value of that day, worked back from NSE's securities list (today's face values) through later splits. A share no longer listed uses the premium alone, and the report says so.

### Trial on 2010-2016 (2026-12-05, one-off script, 71 shares ever members)

| Result | Count |
|---|---|
| Splits and bonuses applied, all confirmed by price | 36 |
| Rights applied | 3 |
| Demergers and schemes marked | 7 |
| Corrections from `overrides` | 1 (Infosys 1:1 bonus, June 2015: the notice gives no ratio) |
| Moves over 20% left unexplained, none repaired | listed in the report |

Against Upstox daily prices (differences over 3% on a day): 59 shares agree on every day with the Infosys correction (without it Infosys differs on the bonus day); 4 differ (BPCL, NMDC, NTPC, VEDL); 8 are not on Upstox (CAIRN, HDFC, IDFC, JPASSOCIAT, RANBAXY, RELCAPITAL, STER, TATAMTRDVR). On the days checked for BPCL, NMDC, NTPC and VEDL the stored figures are NSE's own traded prices; why Upstox differs is not confirmed.

## Two NSE daily files that are wrong at source

Checked 2026-12-05: the zip served for 2 January 2018 holds files dated 2 January **2019**; the one for 6 April 2024 (a Saturday) holds files dated 4 June 2024. Both are refused. 2 January 2018 was a trading day and is therefore missing from the daily data.

### Full run, 2010 to 4 December 2026 (2026-12-05)

4,199 trading days read with no unreadable day; compared with the Nifty 50 total-return dates, only 2 January 2018 is missing. 104 symbols were ever flagged as members (99 companies after renames). 92 splits and bonuses confirmed, 17 rights and small ratios applied, 23 demergers and schemes marked, 2 corrections (Infosys 2015 bonus; Shriram Finance 2025 split, whose notice is not in the files), 2 partly-paid rights not read (Reliance 2020, Tata Steel 2018), 121 moves over 20% left unexplained.

Against Upstox daily prices (over 3% on a day): 79 shares agree on every day, 12 differ (226 days, 182 of them Bajaj Finance, mostly early years), 8 are not on Upstox.

Member counts: 49 instead of 50 on 144 days from 13 July 2023 to 8 February 2024 (the LTIM flag) and on 2 other days; two weekend files (16 May 2010, 11 November 2012) flag no member.

## Not covered yet

exchange holiday calendars (needed from M29 and M30), futures, single stocks, FX, inflation.

## NSE F&O membership on review dates

```bash
quantforge backtest data nse build   # first: review dates come from the daily price tables
quantforge backtest data nse fno
```

A stock counts as available in F&O on a date if that day's F&O file lists a stock future for it. Only the last trading day of each June and December is fetched (settings: `nse_fno` in `config/backtest.json`). Output is under `market_data/nse/fno/`: the original zips, `members.parquet` and `report.json`.

A saved date is not asked for again. A file whose rows carry another date is rejected, a refusal (HTTP 401 or 403) stops the run, and dates that keep failing are listed for the next run.

Run on 2026-12-05: 33 of 33 dates (30 June 2010 to 30 June 2026), 135 to 224 stocks per date. Every symbol has a price row on the same date. Of the 200 most traded stocks on those dates, 129 to 181 had futures. A stock being phased out of F&O is still counted while its last contracts are listed.

## Trading calendar

```bash
quantforge backtest data calendar fetch
quantforge backtest data calendar check --year 2026
```

Source: the holiday list Upstox publishes for NSE (no login), kept by date in `market_data/calendar/holidays.json`. Weekends count only when an entry says NSE is open (special sessions). The list covers the current year, and a year counts as known only with at least `min_entries_per_year` entries (`config/backtest.json`, block `calendar`); any other year is reported as unknown, never assumed.

Checked on 2026-12-07 against the saved daily files: 229 trading days in 2026, no differences, including the Sunday sessions. NSE's terms of use have not been read.
