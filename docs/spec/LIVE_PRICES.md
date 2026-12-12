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

`run` ends by itself once no session is left today (after the 15:30 close, or all day on a weekend or holiday), so nothing idles overnight. Started on a closed day it prints when the next session begins and exits without a token check, a download or a connection. Started before the open on a trading day it waits for 09:00. `--keep-waiting` gives the old behaviour: sleep through the closed hours and carry on the next trading day.

`run` accepts `--symbol X` (repeatable, extra stocks to watch), `--ignore-hours` (connect with the market closed; a test) and `--seconds N` (stop after N seconds; a test).

## Starting it automatically

`deploy/com.quantforge.prices.plist` is a macOS launchd job that runs `quantforge prices run` at 08:55 Monday to Friday. The run exits at the close or at once on a holiday, so the Mac does not keep a process alive. Upstox tokens end every morning and the login needs you to approve it in a browser, so the job only works after `prices login` that morning; with an expired token it stops with the message in `prices_data/run.log`.

```bash
cp deploy/com.quantforge.prices.plist ~/Library/LaunchAgents/
launchctl load ~/Library/LaunchAgents/com.quantforge.prices.plist      # start using it
launchctl unload ~/Library/LaunchAgents/com.quantforge.prices.plist    # stop using it
```

Where the hours and holidays come from: the 09:00 and 15:30 India times are `session` in `config/prices.json` (the NSE session is 09:15 to 15:30; the feed connects at 09:00 for the pre-open). Holidays are Upstox's published list, saved in `market_data/calendar/holidays.json` by `quantforge backtest paper update`; it covers the current year, so after the new year's list is published run `paper update` once, and until then weekdays count as trading days. Special sessions on a holiday (Muhurat trading) are not handled.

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
- **Not yet seen live:** the 15:30 close ending a session and then the whole run on its own, and the scheduled start. The logic is tested with fakes; the first real trading day will show it.
