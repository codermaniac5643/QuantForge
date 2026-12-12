# Chart page

**Document:** `docs/spec/CHARTS.md`
**Updated:** 2026-12-10
**Plan:** [CHART_APP_PLAN.md](../planning/CHART_APP_PLAN.md)

A MarketSmith-style daily, weekly and monthly chart for NSE shares, ported from the owner's earlier post-analysis app. It is for looking back at what the paper accounts did: every paper fill is an arrow, every holding is a row in the trade list, and the printable chart carries the same arrows. It is read only. Nothing on the page can change a ledger, an account or a strategy. The only files it writes are your watchlists and the charts you export into `outputs/charts/`.

## Running it

```bash
quantforge charts build      # about a minute; also the last step of `quantforge backtest paper update`
quantforge serve             # http://127.0.0.1:8765/ opens the app; the charts are at /charts/   (--port, --no-browser)
quantforge serve --accounts-dir paper_accounts/_replays     # look at the rehearsal ledgers instead
quantforge charts export     # printable charts of every traded share into outputs/charts
                             # (--scope open, --tf W, --fmt pdf, --size screen, --months-before 6)
```

The server listens on 127.0.0.1 only, and every page needs a sign-in ([WEB_AUTH.md](WEB_AUTH.md)). Port 8000 is left free for the Upstox login callback.

## Data

| File (under `market_data/charts/`) | Contents |
|---|---|
| `bars.parquet` | One row per share and day: adjusted open, high, low, close and volume, plus the raw close and the adjustment factor. Sorted by share, zstd, 20,000-row groups, so one share reads in about 13 ms. |
| `manifest.json` | Each share's name, first and last day, and row count; how the universe was chosen; any held share without prices. |
| `adjustment_report.json` | What the split, bonus and rights adjustment did. |
| `benchmark.parquet` | Nifty 200 price index, daily, from 2005. |
| `watchlists.json` | Your own lists (plain symbols). |

- **Prices:** QuantForge's own adjustment, the one the backtests and paper accounts use, so a chart and a ledger never disagree. Volume is divided by the same factor, so a split leaves the volume bars level.
- **Which shares:** a share is included if it meets any one of these:
  - It was among the 300 most traded (average traded value over 6 months) at any March, June, September or December month-end since 2010.
  - It was ever on the F&O list.
  - It appears in any paper ledger's fills.
  
  That covers everything the strategies could buy. Settings are in `config/charts.json`.
- **Benchmark:** Nifty 200 (`NSE_INDEX|Nifty 200`), the strategies' benchmark. Each build fetches only new days, with 15 days of overlap. If the overlap differs from the saved history by more than 1%, nothing is merged and the build stops with the reason. Someone should look at that, because the history may have been revised.
- **Large moves:** a one-day move over 40% is flagged on the status line (hover for dates). It may be a corporate action the adjustment does not cover, usually a demerger. Ninety-nine such moves remain across all shares.

## Design

The colours, moving averages (SMA 21, EMA 26, SMA 55, EMA 61, SMA 100), bands and sizes are frozen in `src/quantforge/charts/indicators.py`. The browser receives them from `/api/charts/design` and hard-codes none of them. `tests/charts/design_snapshot.json` holds the old app's values. A test fails if a constant changes. Only the benchmark changed: it is Nifty 200 instead of Nifty 50.

## Paper trades

Built from each account's `ledger.json` fills (`src/quantforge/charts/trades.py`). Account folders whose names start with `_` are skipped.

- **One trade per holding:** a trade is one account's holding of one share. It starts with the buy that opens the position and ends when the position is back to zero. Top-ups and trims in between are legs of the same trade. A share held by two accounts gives two trades.
- **Splits and bonuses:** a fill is recorded at that day's real price and share count, and the engine rescales a holding when a split happens. Every leg is therefore converted to the terms of the trade's first day, using the chart store's adjustment factor: price × factor(day) ÷ factor(first day), and units the other way. Rupee amounts do not change. A trade with no corporate action inside it shows exactly the ledger's numbers. Arrows and their tooltips show the real fill price and shares.
- **P&L:** average cost. A sell realises (sell price − average cost) on the units sold. Net P&L takes off every charge of the trade. An open trade's unrealised P&L uses the account's own holding value, as of its ledger date. There is no R-multiple, because the strategies have no stop-loss. The table shows days held instead.
- **Dividends:** the ledger credits dividends to cash without saying which share paid them, so trade P&L is price P&L only. The panel shows each account's starting capital → final capital. Hover over it to see "dividends and other" (cash − starting capital − every fill's cash flow). For the 2022 replays this was ₹13,556 for the mix and ₹0 for momentum, whose experiment pays no dividends. With dividends included, the trades reconcile to the ledger's equity to the rupee.
- **Warnings** (⚠ in the table):
  - a fill whose adjusted price is more than 2% outside that day's bar
  - a fill on a day with no bar
  - a sell with no open position
  - an open trade the account's holdings do not list
  - a share with no chart prices (for example, the sector replay's index funds)
- **Lists:** "Traded (paper)" and one "Held now: <account>" list for each account are built from the ledgers, not stored. The account filter limits both the table and the arrows.

## Printing and export

`src/quantforge/charts/plotter.py` is the old app's matplotlib render, copied verbatim apart from its imports. The page's Print A4 button opens a PDF of the visible window. Export… offers:
- PDF, JPG or PNG
- A4 or wide-screen
- one chart, or several shares
- for several shares, a ZIP or one combined PDF
- download, or save into `outputs/charts/` (git-ignored)

File names are built from known symbols. Nothing from the browser becomes a path, and ZIP entries are reduced to plain file names before saving.

**Check against the old app (2026-12-10):** ADANIPORTS, 19 Jan to 4 Dec 2026, against the old `outputs/charts/ADANIPORTS_chart.jpg`. These were identical:
- the bars
- all five moving averages
- volume and its 50-day average (29.3L)
- the 52-week high-low (1,979.00 – 1,292.00)

These differed, as chosen:
- the benchmark band (Nifty 200, not Nifty 50)
- the last day (our data ends 4 December)

**Arrows checked by hand:** three 2022 momentum-replay fills, COFORGE 2021-12-31, INFY 2022-06-30 and ITC 2022-06-30. Each equals NSE's own closing price that day (that replay's fill rule), and each arrow sits on its bar.

## Routes

| Route | Returns |
|---|---|
| `GET /charts/` | The page (`/` redirects here) |
| `GET /api/charts/version` | Build, last price day, share count, benchmark name, default symbol |
| `GET /api/charts/design` | The frozen design constants |
| `GET /api/charts/search?q=&limit=` | Matches ranked: exact symbol, symbol prefix, name prefix, symbol substring, name substring |
| `GET /api/charts/bars/{symbol}?tf=D\|W\|M` | Bars, averages, volume average, benchmark band, RS line, header figures, large moves. 404 for an unknown symbol |
| `GET`/`PUT /api/charts/watchlists` | Your lists. Unknown symbols are dropped. The body may be at most 1 MB |
| `GET /api/charts/trades?account=&symbol=&status=open\|closed` | Paper trades, newest activity first |
| `GET /api/charts/accounts` | Each account's starting and final capital, dividends and other, and what it holds now |
| `GET /api/charts/export/{symbol}?tf=&fmt=pdf\|jpg\|png&size=a4\|screen&start=&end=&download=` | The printable chart with arrows |
| `POST /api/charts/export/bulk[?save=true]` | `{symbols, tf, fmt, size, window: trade\|recent, months_before, combine_pdf}`: a ZIP or one PDF, or saved into `outputs/charts/`. Unknown shares are reported, never fatal |

Every route needs a sign-in, and changes need the CSRF token ([WEB_AUTH.md](WEB_AUTH.md)). Symbols are only looked up in the manifest, so no file path ever comes from the browser. Every response is sent with `Cache-Control: no-store` and `X-Content-Type-Options: nosniff`.

## Inside the app

The app shows this page at `/app/#/charts` (and `#/charts?symbol=X`, `?trade=<id>`) in a frame under its navbar; share links across the app open it there. Inside the app the page hides its own user name and sign-out, which the navbar already has. `/charts/` is the only path that may be framed, and only by this server (`X-Frame-Options: SAMEORIGIN`, `frame-ancestors 'self'`); every other page refuses all frames.
