# Indian Stock Data: Plan

**Audience:** the project owner (to review later) and AI agents (to build from)
**Date:** 2026-12-03
**State:** steps 1 (download), 2 (reading) and 4 (adjustment) have been run on 2010 to 4 December 2026 (updated 2026-12-05; adjustment covers Nifty 50 members only). Step 5 is built and fetched. Steps 3 and 6 are not complete.

## 1. Goal

A history of Indian stocks that is good enough to backtest on: every stock that traded each day, including those later delisted, with splits and bonuses handled and every remaining gap or oddity reported.

## 2. Sources

| Source | Use | Seen in tests on 2026-12-03 |
|---|---|---|
| NSE daily PR zips | **Main source for stocks** | Samples from 2010 to 2026 download and read. The 2005 and 2008 samples tried returned "not found". HDFC Ltd and DHFL, both since gone, are in the 2017 sample. Prices are as traded |
| NSE corporate action notices (`bc` file in the same zip) | Splits, bonuses, dividends | Ex-date and a free-text purpose, such as `BONUS 1:3`. Dates are written two ways across the years. A notice repeats on many days, and some have no ex-date |
| Upstox historical candles | Index history; cross-check of adjustments | Reliance and Nifty Bank return data from 2000. Reliance bonuses are adjusted. Several large one-day drops remain (FISCHER, INDIAGLYCO, VEDL, HEGAM, SIEMENS); causes not confirmed. HDFC Ltd and DHFL are rejected. One request covers at most about 10 years |

NSE's and Upstox's terms of use have not been read. Keep the data private and out of git.

## 3. Storage

Parquet files under `market_data/nse/` (not in git). No database and no CSV.

| Layer | Folder | Rule |
|---|---|---|
| Original zips | `raw/<year>/` | Never edited |
| Daily prices as traded | `daily/<year>.parquet` | Rebuilt from the zips |
| Corporate action notices | `actions/<year>.parquet` | As printed, repeats included |
| Adjusted prices | not built | Rebuilt from the two layers above every time; never appended to |

Estimated size from 2010: about 10 million rows, under 0.5 GB as Parquet, about 3 GB of zips.

## 4. Running the download

```bash
quantforge backtest data nse download --from 2010-01-01   # --to defaults to yesterday
quantforge backtest data nse status
quantforge backtest data nse build
```

The full download asks for about 6,200 calendar days with a one-second pause between requests. Expect a few hours (an estimate; not timed).

On a Mac, `caffeinate -i quantforge backtest data nse download --from 2010-01-01` keeps the machine from sleeping.

### Fail-safes (built, covered by tests)

| What happens | Behaviour |
|---|---|
| You press Ctrl-C, or the program or machine stops | Run the same command again. Saved days are not asked for again |
| A file arrives half-downloaded, damaged, as a web page, or for the wrong date | It is not saved. Retried with growing waits, then listed to try again next run |
| Several dates in a row fail | The run stops: offline or blocked |
| The server refuses (HTTP 401 or 403) | The run stops at once |
| Ten weekdays in a row have no file | The run stops: the address may have changed. Those dates are not remembered as empty |
| A file is not there yet (last 7 days) | Asked for again next run |
| A saved zip is altered or damaged later | Set aside as `.damaged` and downloaded again |
| The progress record is damaged | Set aside; rebuilt from the saved zips. Only the list of empty dates is lost |
| Two runs at once | The second is refused |
| A temporary stop (network down, failed dates, failed write) | Restarts by itself, up to 20 times, waiting longer each time. Not after a refusal, a nearly full disk or Ctrl-C, nor when a completed run fails on the same dates twice |
| Less than 5 GB of disk left | The run stops |
| A day cannot be read during `build` | Listed with the reason; other days are still built. The next build tries again |
| `build` is run again | Years whose zips have not changed are skipped |

Limits are in `config/backtest.json` under `nse_bhavcopy`.

## 5. Steps

| # | Step | State | Done when |
|---|---|---|---|
| 1 | Resumable download | Built | Full history saved with no date left to try again |
| 2 | Read into yearly tables, check rows | Built | Every saved day reads; counted problems reviewed |
| 3 | Symbols: link renames, split stock rows from index rows | Not built | One company is one series. The `pd` file has **no ISIN**, so another NSE file is needed |
| 4 | Adjust for splits and bonuses | Built and run on all years for Nifty 50 members ([data notes](../spec/BACKTEST_DATA.md)) | Adjusted prices match Upstox on sample stocks; every large move without a notice is listed |
| 5 | Index history from Upstox | Built and fetched ([data notes](../spec/BACKTEST_DATA.md)) | Nifty and sector indices saved as QuantForge data sets |
| 6 | Connect to the backtest: stock list as of each day | Not built | A contract runs on a stock universe that uses only data known that day |

The engine does not run single-stock universes yet, so step 6 includes engine work. The Century breakout on indices needs no stock data; it still needs the contract to accept another market and price-only data.

## 6. Edge cases and fixes

| Problem | What goes wrong | Fix | Who decides |
|---|---|---|---|
| Delisted stocks | Losers vanish; results look too good | Stock list from each day's own file | built into the source |
| Splits and bonuses | False crash, false stop-out | Read ratio from the notice; unreadable notices are listed, not guessed | agent |
| Demergers | False crash; notice may give no ratio | Estimate from the ex-day gap, close the trade the day before, or leave the stock out | **user** |
| Rights issues | Smaller false drop | Adjust, or leave as traded | **user** |
| Dividends | Returns leave them out | Price-only first, labelled; add later from the notices | **user** (when) |
| Old data appended to new | Old prices miss a later adjustment | Rebuild adjusted prices every time | built into the design |
| Renamed symbols | One company looks like two | Link by ISIN and NSE change records | agent |
| Circuit limits | Backtest trades when nobody could | Flag locked days; choose how orders behave | **user** |
| Series other than EQ (BE, BZ, SM, ST, government securities and so on) | Different rules, or not shares at all | Series kept on every row; choose what can be traded | **user** |
| Weekend special sessions, holidays | Averages and stops shift | Every calendar day is asked for; compare against a trading calendar | agent |
| Liquidity and price filters | Using today's figures to pick past stocks | Filter on data known that day only | built into step 6 |
| Open or low inconsistent with close | Wrong stop fills | Counted by `build`, never repaired; choose to skip or keep | **user** |
| Wrong or revised file | Silent change in results | Zips are hashed and kept; a data set snapshot is never overwritten | built |

## 7. Questions to settle at the next review

1. Start date: 2010, or search for older files at other addresses.
2. The rows marked **user** in section 6.
3. Trading costs for India (brokerage, taxes, slippage), chosen for each run.
4. Interest rate for idle cash and borrowing.
5. Which indices for the Century breakout test.
