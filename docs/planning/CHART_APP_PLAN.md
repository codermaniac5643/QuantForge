# Plan: the post-analysis chart app inside QuantForge

**Date:** 2026-12-10  
**Source:** `~/Desktop/Job_Projects/CodeManiac/post_analysis` (read only; that folder is not changed)  
**Owner decisions (2026-12-10):** move the chart app into QuantForge; show **only the paper bot's fills**; **no crypto**; keep the **white MarketSmith design unchanged**, as a white chart panel inside the dark app.

## What it is for

Every fill from the three paper accounts, drawn on its stock's chart. The chart has the MarketSmith design: moving averages, log axes, volume with its 50-bar average, the benchmark band and the RS line. It answers the post-analysis questions: why the rules bought or sold it, where it stood against its averages and the market, and how the holding went. The printed chart (A4 PDF or JPG) is the same matplotlib render as the old app, so it matches your existing charts.

## What moves and what changes

| From post_analysis | In QuantForge | Change |
|---|---|---|
| `indicators.py` (design constants, MAs, RS, ticks) | `src/quantforge/charts/indicators.py` | None. The design is frozen, and a test pins every colour and constant. |
| `plotter_annotater.py` + `exporter.py` (matplotlib print) | `src/quantforge/charts/render.py` | Same drawing code. It takes QuantForge prices and paper fills as input. |
| `app/series.py` (bars, MAs, benchmark, RS, header stats) | `src/quantforge/charts/series.py` | Reads QuantForge's prices instead of the parquet cache |
| `app/trades.py` (P&L, average in/out, markers, warnings) | `src/quantforge/charts/trades.py` | Input is the paper ledgers' fills, not a journal import |
| `app/export.py` (A4/JPG/PDF, bulk) | `src/quantforge/charts/export.py` | Symbols come from the accounts |
| `web/` (Lightweight Charts 5.3.0, bundled, offline) | `web/charts/` | Crypto, journal import and the Upstox/Binance refresh buttons removed |
| `app/server.py` routes | the QuantForge web service (`quantforge serve`, 127.0.0.1) | Becomes the first part of the dashboard's backend |
| `market_data.py`, `adjust.py`, `upstox.py`, `refresh.py`, `binance.py`, its 276 MB cache | **not moved** | QuantForge already has the NSE data, its own adjustment and the daily `paper update` |

## Prices: one source for chart and ledger

- **Bars:** QuantForge's NSE daily tables, adjusted for splits and bonuses with QuantForge's own adjustment (the one the engine uses). A chart and an account then never disagree about a price.
- **Fill arrows:** a fill happened at the raw open of its day. On an adjusted chart, its arrow is placed at the fill price times the same adjustment factor, so it sits on its bar. The tooltip shows the **actual** fill price and shares from the ledger.
- **Freshness:** bars run through the last day `paper update` loaded. Today's live price (from `live_prices`) can be shown as a last-price line, marked live, never as a finished bar.
- **Benchmark:** Nifty 200, the strategies' benchmark (decided 2026-12-10; the design's Nifty 50 was the only change). It is fetched from Upstox's public historical service by `quantforge charts build`, which `paper update` runs as its last, never fatal, step.

## Paper fills become trades

- **One trade per holding:** for each account and stock, a trade runs from the first buy that opens a position until the position returns to zero. Rebalance top-ups and trims within a holding are legs of the same trade.
- **Figures:** each trade has average in and out, shares, realised and unrealised P&L (after the ledger's costs), holding days, and open or closed. There is no R-multiple, because the strategies have no stop-loss. Exit reasons come from the ledger (review, a stock leaving the list).
- **Accounts:** a filter for mix, momentum and low volatility. A stock held by two accounts shows both, each selectable.
- **Before the first review:** the accounts hold nothing yet. The chart page works for any stock, and shows "no paper trades yet" until 2027-01-01.

## Pages and routes

- **Chart page:**
  - symbol search over the stocks QuantForge has data for
  - auto watchlists: "Held now" per account, and "Traded"
  - D/W/M timeframes
  - a trade list with totals
  - clicking a trade zooms to it
  - Print A4 and Export
- **API:** `/api/charts/design`, `/api/charts/search`, `/api/charts/bars/{symbol}?tf=`, `/api/charts/trades?account=&symbol=&status=`, and `/api/charts/export/{symbol}`, plus a bulk export. Everything is read-only. Export writes to `outputs/charts/` only.
- **Security:** it binds 127.0.0.1 only, with no login (laptop only, as decided). Symbols are checked against the known list, and no file path ever comes from the browser.

## Milestones

1. **Backend skeleton and data:**
   - `quantforge serve` (FastAPI on 127.0.0.1)
   - `charts/indicators.py`, plus a test that the design constants equal the source
   - `charts/series.py` on QuantForge prices
   - the benchmark index step added to `paper update`
2. **Chart page:** the old `web/` ported, with crypto, import and refresh removed. A side-by-side check against an old `outputs/charts` JPG for the same symbol and window.
3. **Paper trades:** fills to trades, arrows, the trade panel and filters, all tested on the rehearsal ledgers (data cut at 2026-06-30) so arrows can be checked before real fills exist.
4. **Print and export:** the matplotlib render with paper arrows, A4 PDF and JPG, and bulk export of every traded stock.
5. **Docs:** README and `docs/spec/CHARTS.md`.

**Manual arrow check:** three fills from the 2022 momentum replay, checked against `market_data/nse/daily`:
- COFORGE buy of 4 on 2021-12-31 at 5,890.35
- INFY sell of 26 on 2022-06-30 at 1,461.90
- ITC buy of 138 on 2022-06-30 at 273.50

Each equals NSE's closing price that day, which is that replay's fill rule. Each arrow sits on its own bar. The June rehearsal ledgers were in a temporary folder that no longer exists, so the 2022 replays were used instead.

## Tests

- **Copied tests:** the old app's indicator, series and export tests, adapted.
- **New tests:**
  - fills to trades (opening, top-ups, trims, closing, a stock in two accounts, open at the data end)
  - adjusted arrow placement across a split
  - the design-constant parity test
  - route tests (unknown symbol is 404; no path from the browser reaches the disk)
- **Manual check:** run the June rehearsal ledgers through the page and check three arrows by hand against the NSE file.

## Status (2026-12-10)

All five milestones are done. The details are in [CHARTS.md](../spec/CHARTS.md).

1. **Backend and data:**
   - `quantforge charts build`: 1,249 shares through 2026-12-04, and Nifty 200 from 2005
   - `quantforge serve`
   - `paper update` runs the chart step last, and a failure there never stops the update
2. **Chart page:** crypto, import and refresh are removed. Side-by-side check: the ADANIPORTS print matches the old app's JPG, except for the benchmark.
3. **Paper trades:**
   - fills become trades, with legs converted across splits
   - arrows, the trade list, an account filter and "Held now" lists
   - each account's starting → final capital, with dividends shown separately
   - checked on the 2022 replay ledgers: 258 trades, and with dividends included they reconcile to the ledgers' equity to the rupee
4. **Print and export:** the verbatim matplotlib render with arrows; one chart or many shares; ZIP or combined PDF; download, or save into `outputs/charts`. `quantforge charts export` does a batch export (67 open replay positions in 33 seconds).
5. **Docs:** README and `docs/spec/CHARTS.md`.

**Tests:** `tests/charts/test_charts.py` and `tests/charts/test_trades_export.py`, 29 tests.

**Next:** the chart page joins the dashboard after the main frontend is built. JWT authentication comes before that (owner, 2026-12-10).
