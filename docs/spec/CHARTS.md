# Chart page

**Document:** `docs/spec/CHARTS.md`
**Updated:** 2026-12-10
**Plan:** [CHART_APP_PLAN.md](../planning/CHART_APP_PLAN.md)

A MarketSmith-style daily, weekly and monthly chart for NSE shares, ported from the owner's earlier post-analysis app. It is for looking back at what the paper accounts did. It is read only. Nothing on the page can change a ledger, an account or a strategy.

## Running it

```bash
quantforge charts build      # about a minute; also the last step of `quantforge backtest paper update`
quantforge serve             # http://127.0.0.1:8765/charts/   (--port, --no-browser)
```

The server listens on 127.0.0.1 only and has no login. Port 8000 is left free for the Upstox login callback.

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

## Routes

| Route | Returns |
|---|---|
| `GET /charts/` | The page (`/` redirects here) |
| `GET /api/charts/version` | Build, last price day, share count, benchmark name, default symbol |
| `GET /api/charts/design` | The frozen design constants |
| `GET /api/charts/search?q=&limit=` | Matches ranked: exact symbol, symbol prefix, name prefix, symbol substring, name substring |
| `GET /api/charts/bars/{symbol}?tf=D\|W\|M` | Bars, averages, volume average, benchmark band, RS line, header figures, large moves. 404 for an unknown symbol |
| `GET`/`PUT /api/charts/watchlists` | Your lists. Unknown symbols are dropped. The body may be at most 1 MB |
| `GET /api/charts/trades` | Paper trades. Empty until milestone 3 |

Symbols are only looked up in the manifest, so no file path ever comes from the browser. Every response is sent with `Cache-Control: no-store` and `X-Content-Type-Options: nosniff`.

## Not built yet

- Buy and sell arrows from paper fills, and the trade list (milestone 3).
- Print to A4 and export to JPG/PDF (milestone 4).
- The page in the main dashboard, once the main frontend is built.
