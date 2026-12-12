# src/quantforge/cli/commands/prices.py
"""
quantforge prices login|status|lookup|run|show

Live prices from Upstox's websocket, for display. They never change a ledger: the
paper accounts are marked from NSE's daily files.
"""

from __future__ import annotations

import asyncio
import json
import time
import webbrowser
from datetime import datetime, timezone
from pathlib import Path

import click

_CONFIG = Path("config")


def _config():
    from quantforge.prices.config import load_prices_config

    try:
        return load_prices_config(_CONFIG)
    except (OSError, ValueError) as error:
        raise click.ClickException(f"config/prices.json: {error}") from error


def _creds():
    from quantforge.config.settings import settings
    from quantforge.prices.auth import AppCredentials, AuthError

    try:
        return AppCredentials.from_settings(settings)
    except AuthError as error:
        raise click.ClickException(str(error)) from error


def _store(config):
    from quantforge.prices.auth import TokenStore

    return TokenStore(config.path("token"))


def _clock(config):
    from quantforge.backtesting.data import calendar
    from quantforge.prices.hours import MarketClock

    app = json.loads((_CONFIG / "backtest.json").read_text(encoding="utf-8"))
    known = calendar.Calendar.load(Path(app["paths"]["data_dir"]), calendar.CalendarSettings(**app["calendar"]))
    return MarketClock(config.session, known.is_trading_day if known else (lambda day: None))


def _accounts_dir() -> Path:
    app = json.loads((_CONFIG / "backtest.json").read_text(encoding="utf-8"))
    return Path(app["paper"]["accounts_dir"])


def _quiet_sql() -> None:
    import logging

    from quantforge.database.connection import engine

    engine.echo = False
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)


@click.group("prices")
def prices_group() -> None:
    """Live prices from Upstox (display only; no orders, no ledger changes)."""
    _quiet_sql()


@prices_group.command("login")
@click.option("--no-browser", is_flag=True, help="Print the link instead of opening it.")
def login_cmd(no_browser: bool) -> None:
    """Log in to Upstox (needed once a day): opens the login page and saves the token."""
    from quantforge.prices import auth

    config, creds = _config(), _creds()
    state = auth.new_state()
    url = auth.login_url(config.upstox, creds, state)

    def listening() -> None:
        click.echo("Open this link, log in to Upstox, and approve:\n\n  " + url + "\n")
        if not no_browser:
            webbrowser.open(url)
        click.echo(f"Waiting up to {config.callback.timeout_seconds:.0f}s for the redirect to {creds.redirect_uri} ...")

    try:
        code = auth.capture_code(creds.redirect_uri, state, config.callback.timeout_seconds, listening)
        token = auth.exchange_code(config.upstox, creds, code)
    except auth.AuthError as error:
        raise click.ClickException(str(error)) from error
    _store(config).save(token)
    click.echo("Logged in. The token is saved for today (prices_data/upstox_token.json, readable by you only).")


@prices_group.command("status")
def status_cmd() -> None:
    """The token, the market clock and the newest stored price."""
    from quantforge.database.connection import SessionLocal
    from quantforge.database.repositories.prices import LivePriceRepository
    from quantforge.prices import auth

    config = _config()
    store = _store(config)
    token = store.load()
    if token is None:
        click.echo("token: none saved. Run: quantforge prices login")
    else:
        valid = auth.token_is_valid(config.upstox, token)
        saved = store.saved_at()
        click.echo(f"token: saved {saved:%Y-%m-%d %H:%M} UTC; Upstox says "
                   + {True: "valid", False: "EXPIRED (run: quantforge prices login)",
                      None: "unknown (could not reach Upstox)"}[valid])
    click.echo(f"market: {_clock(config).describe()}")
    with SessionLocal() as session:
        rows = LivePriceRepository(session).all()
    if not rows:
        click.echo("stored prices: none yet")
    else:
        newest = max(r.updated_at for r in rows)
        age = (datetime.now(timezone.utc) - newest).total_seconds()
        click.echo(f"stored prices: {len(rows)}; newest {age:.0f}s old"
                   + ("  (STALE)" if age > config.storage.stale_after_seconds else ""))


@prices_group.command("lookup")
@click.argument("symbol")
def lookup_cmd(symbol: str) -> None:
    """The Upstox instrument key for an NSE symbol."""
    from quantforge.prices import instruments

    try:
        found = instruments.load(_config())
    except instruments.InstrumentError as error:
        raise click.ClickException(str(error)) from error
    key = found.key_for(symbol)
    if key:
        click.echo(f"{symbol.upper()}: {key}")
    else:
        near = found.suggestions(symbol)
        raise click.ClickException(f"no NSE equity {symbol.upper()!r}" + (f"; near: {', '.join(near)}" if near else ""))


@prices_group.command("run")
@click.option("--symbol", "extra", multiple=True, help="Also watch this NSE symbol (repeatable).")
@click.option("--ignore-hours", is_flag=True, help="Connect even when the market is closed (a test).")
@click.option("--seconds", type=float, default=None, help="Stop after this many seconds (a test).")
@click.option("--keep-waiting", is_flag=True,
              help="After the close, or on a weekend or holiday, wait for the next session instead of exiting.")
def run_cmd(extra: tuple[str, ...], ignore_hours: bool, seconds: float | None, keep_waiting: bool) -> None:
    """Stream prices for what the accounts hold (plus Nifty 200) into the database, in market hours.

    Ends by itself once no session is left today, so nothing idles overnight or on a weekend.
    """
    from quantforge.database.connection import SessionLocal
    from quantforge.database.repositories.prices import LivePriceRepository
    from quantforge.prices import feed, instruments
    from quantforge.prices.auth import AuthError
    from quantforge.prices.connection import make_connect
    from quantforge.prices.subscribe import build

    config = _config()
    clock = _clock(config)
    if not ignore_hours and not keep_waiting and clock.finished_for_today():
        # Nothing to do: no token check, no download, no connection.
        click.echo(f"market {clock.describe()}; the next session starts {clock.next_start():%a %d %b %H:%M}. Nothing to run.")
        return
    store = _store(config)
    if store.load() is None:
        raise click.ClickException("no Upstox token: run `quantforge prices login` first")
    try:
        found = instruments.load(config)
    except instruments.InstrumentError as error:
        raise click.ClickException(str(error)) from error
    sub = build(config, found, _accounts_dir(), list(extra))
    if not sub.keys:
        raise click.ClickException("nothing to subscribe")
    click.echo(f"subscribing {len(sub.keys)} instruments: "
               + ", ".join(sorted(sub.symbols.values())[:12]) + (" ..." if len(sub.keys) > 12 else ""))
    if sub.unmatched:
        click.echo(f"no Upstox key for: {', '.join(sub.unmatched)} (skipped)")
    if sub.unknown_keys:
        click.echo(f"not in the instrument list: {', '.join(sub.unknown_keys)} (skipped)")

    in_session = (lambda: True) if ignore_hours else clock.in_session
    started = time.monotonic()
    stats = feed.FeedStats()

    def sink(ticks: list[feed.Tick]) -> None:
        rows = [{"instrument_key": t.key, "symbol": sub.symbols.get(t.key, t.key), "ltp": t.ltp,
                 "prev_close": t.prev_close, "traded_at": t.traded_at, "updated_at": t.received_at} for t in ticks]
        with SessionLocal() as session:
            LivePriceRepository(session).upsert_many(rows)
            session.commit()

    async def wait_for_session() -> None:
        wait = min(clock.seconds_to_next_start(), 1800)
        click.echo(f"market {clock.describe()}; checking again in {wait / 60:.0f} min")
        await asyncio.sleep(wait)

    def stop() -> bool:
        return seconds is not None and time.monotonic() - started >= seconds

    connect = make_connect(config.upstox, store.load)
    # A run limited by --seconds also ends the session itself, not only the outer loop.
    session_open = (lambda: in_session() and not stop())

    async def make_session() -> None:
        await feed.session(keys=sub.keys, connect=connect, in_session=session_open, sink=sink,
                           flush_seconds=config.storage.flush_seconds,
                           recv_timeout=config.session.recv_timeout_seconds,
                           monotonic=time.monotonic, stats=stats)

    async def main() -> None:
        await feed.run_forever(
            make_session=make_session, in_session=in_session, wait_for_session=wait_for_session,
            sleep=asyncio.sleep, delay=config.reconnect.delay_seconds,
            max_failures=config.reconnect.max_consecutive_failures,
            long_pause=config.reconnect.long_pause_seconds, stats=stats, stop=stop, log=click.echo,
            done=(lambda: False) if keep_waiting or ignore_hours else clock.finished_for_today)

    try:
        asyncio.run(main())
    except feed.FeedStopped as error:
        raise click.ClickException(str(error)) from error
    except AuthError as error:
        raise click.ClickException(str(error)) from error
    except KeyboardInterrupt:
        click.echo("\nstopped")
    if not keep_waiting and not ignore_hours and clock.finished_for_today():
        click.echo("the market is closed for today: stopped. It starts again on the next trading day.")
    click.echo(f"sessions {stats.sessions}, messages {stats.messages}, prices {stats.ticks}, "
               f"skipped {stats.skipped_messages}, failures {stats.failures}")


@prices_group.command("show")
def show_cmd() -> None:
    """The stored prices, with how old each is and the change from the previous close."""
    from quantforge.database.connection import SessionLocal
    from quantforge.database.repositories.prices import LivePriceRepository

    config = _config()
    with SessionLocal() as session:
        rows = LivePriceRepository(session).all()
    if not rows:
        click.echo("no prices stored yet: run `quantforge prices run`")
        return
    now = datetime.now(timezone.utc)
    for r in rows:
        age = (now - r.updated_at).total_seconds()
        change = f"{(r.ltp / r.prev_close - 1):+.2%}" if r.prev_close else "   n/a"
        flag = "  STALE" if age > config.storage.stale_after_seconds else ""
        click.echo(f"{r.symbol:22} {r.ltp:>12,.2f} {change:>8}  {age:>6.0f}s old{flag}")
