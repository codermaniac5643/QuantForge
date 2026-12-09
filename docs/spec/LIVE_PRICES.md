# Live prices (Upstox websocket)

**Status:** built, tested with fakes and a local websocket server, and **run against Upstox on 2026-12-09 during market hours**: login worked, one session of 60 s read 257 messages (364 prices, none skipped, no failures) for RELIANCE, TCS, HDFCBANK and Nifty 200, all stored and shown with their change from the previous close.

Live prices are **display only**. They feed the dashboard so an account's value moves during the day. They never touch a ledger: fills, daily values and reviews come from NSE's daily files, and the agent has no tool that reads or writes prices.

## Daily use

```bash
quantforge prices login      # once a day: opens Upstox, you approve, the token is saved
quantforge prices status     # token valid? market open? how old is the newest price?
quantforge prices run        # in market hours: stream prices for what the accounts hold + Nifty 200
quantforge prices show       # the stored prices, change from the previous close, age, STALE flag
quantforge prices lookup RELIANCE   # an NSE symbol's Upstox instrument key
```

`run` accepts `--symbol X` (repeatable, extra stocks to watch), `--ignore-hours` (connect with the market closed; a test) and `--seconds N` (stop after N seconds; a test).

## Setup (once)

1. In your Upstox developer app, register the redirect `http://127.0.0.1:8000/callback` (any local port works if `.env` matches).
2. Add to `.env` (see `.env.example`): `UPSTOX_API_KEY`, `UPSTOX_API_SECRET`, `UPSTOX_REDIRECT_URI`.
3. `alembic upgrade head` (migration 005 adds `live_prices`).

## How it works

| Step | Code |
|---|---|
| Login: open Upstox's page, catch the redirect on this Mac only, check the random `state`, exchange the code | `prices/auth.py` |
| Token on disk: `prices_data/upstox_token.json`, mode 600, git-ignored, written atomically; never put in `.env` | `prices/auth.py` |
| Which key for which stock: Upstox's public `NSE.json.gz`, refreshed when older than 24 h, size-capped | `prices/instruments.py` |
| What to subscribe: stocks held in any ledger + `always_subscribe` (Nifty 200) + `--symbol` extras | `prices/subscribe.py` |
| Feed address: `GET /v3/feed/market-data-feed/authorize` with the token; 401 means log in again | `prices/connection.py` |
| Messages: binary protobuf, decoded by a small wire reader (no generated code); bad messages are skipped and counted | `prices/feed.py` |
| Hours: NSE trading days from QuantForge's holiday calendar, 09:00 to 15:30 India time; weekdays when the year's holidays are unpublished | `prices/hours.py` |
| Storage: newest price per instrument in `live_prices`, written about once a second; an older tick never overwrites a newer one | `database/repositories/prices.py` |
| Keeping going: a drop is retried after 5 s; five in a row pause 5 min; an expired token ends the run with a clear message | `prices/feed.py` |

Everything adjustable is in `config/prices.json`. `prices/MarketDataFeed.proto` is Upstox's published schema, kept for reference.

## Things to know

- **The token lasts one day.** Run `prices login` each morning before `prices run`. A run started with an expired token stops and says so.
- **Subscriptions are read when a session starts.** If an account's holdings change during the day (they change only after `paper update`), restart `prices run` to pick up the new stocks.
- **Symbols without a key.** A held symbol Upstox no longer lists (a renamed or delisted stock) is reported and skipped, not an error.
- **Staleness.** A price older than `stale_after_seconds` (60) is flagged STALE in `show` and `status`; a dashboard must show it as such, not as a live number.
- **Security.** The login server listens on 127.0.0.1 only and accepts one request with the right path and `state`; error messages never repeat the secret, the code or Upstox's reply body.
- **Not yet seen live:** the 15:30 close ending a session on its own, and the next-morning login and restart. A long unattended run has not been tried.
