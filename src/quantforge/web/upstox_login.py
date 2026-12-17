# src/quantforge/web/upstox_login.py
"""
Upstox login from the web page, for a host where the terminal is not used.

The signed-in user presses "Connect Upstox": the server makes a random `state`, remembers it for
ten minutes, and returns Upstox's login address. Upstox sends the browser back to /prices/callback
with a `code` and that `state`. That request carries no sign-in (the browser arrives from another
site, so a SameSite=Strict cookie is not sent), so the state is the proof: it must be one the server
made, unused and not expired. The code is exchanged for the day's token, which is saved the same way
`quantforge prices login` saves it. Nothing here repeats the code, the secret or Upstox's reply.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable

from fastapi import Request

TTL_SECONDS = 600


class PendingLogins:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._states: dict[str, tuple[float, str]] = {}
        self._lock = threading.Lock()

    def add(self, state: str, username: str = "") -> None:
        with self._lock:
            now = self._clock()
            self._states = {s: v for s, v in self._states.items() if v[0] > now}
            self._states[state] = (now + TTL_SECONDS, username)

    def take(self, state: str) -> str | None:
        """The name of the person who started this login, once, for a state this server made and has not
        yet used or let expire; otherwise None. (A login started with no name gives "".)"""
        with self._lock:
            found = self._states.pop(state, None)
        return found[1] if found is not None and found[0] > self._clock() else None


# ── the two routes ───────────────────────────────────────────────────────────

_PAGE = ('<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
         "<title>QuantForge</title><body style=\"font:16px/1.5 system-ui,sans-serif;max-width:32rem;margin:4rem auto;padding:0 1rem\">"
         "<h1>{title}</h1><p>{text}</p><p><a href=\"/app/#/system\">Back to QuantForge</a></p>")


def install(app, b, *, credentials=None, exchange=None, store=None, pending: PendingLogins | None = None) -> PendingLogins:
    """Add POST /api/prices/login (signed in) and GET /prices/callback (the browser coming back from Upstox)."""
    from fastapi import HTTPException, Query
    from fastapi.responses import HTMLResponse
    from starlette.concurrency import run_in_threadpool

    from quantforge.plans.service import PlanError
    from quantforge.prices import auth
    from quantforge.prices.config import load_prices_config

    pending = pending or PendingLogins()
    config = load_prices_config(b.config_dir)

    def creds() -> auth.AppCredentials:
        if credentials is not None:
            return credentials()
        from quantforge.config.settings import settings

        try:
            found = auth.AppCredentials.from_settings(settings)
        except auth.AuthError as error:
            raise HTTPException(503, str(error)) from error
        return found

    def token_store(username: str = ""):
        if store is not None:
            return store()
        folder = b.workspaces.path(username) if (getattr(b, "workspaces", None) is not None and username) else b.root
        return auth.TokenStore(config.path("token", folder))

    @app.post("/api/prices/login")
    def start(request: Request) -> dict:
        user = getattr(getattr(request.state, "user", None), "username", "")
        if user and getattr(b, "plans", None) is not None:
            try:
                b.plans.require(user, "live_prices")
            except PlanError as error:
                raise HTTPException(error.status, error.detail) from None
        found = creds()
        if not found.redirect_uri.endswith("/prices/callback"):
            raise HTTPException(503, "set UPSTOX_REDIRECT_URI to https://<this host>/prices/callback, and register "
                                     "the same address in your Upstox app, to log in from the web page")
        state = auth.new_state()
        pending.add(state, user)
        return {"url": auth.login_url(config.upstox, found, state)}

    @app.get("/prices/callback", include_in_schema=False)
    async def callback(code: str = Query("", max_length=2000), state: str = Query("", max_length=200),
                       error: str = Query("", max_length=200)) -> HTMLResponse:
        def page(title: str, text: str, status: int = 200) -> HTMLResponse:
            return HTMLResponse(_PAGE.format(title=title, text=text), status_code=status)

        who = pending.take(state) if state else None
        if who is None:
            return page("Login link expired", "This Upstox login was not started here, or it is more than ten minutes old. "
                                              "Press Connect Upstox again.", 400)
        if error or not code:
            return page("Upstox did not log you in", "Nothing was saved. Press Connect Upstox to try again.", 400)
        try:
            exchanged = exchange or (lambda c: auth.exchange_code(config.upstox, creds(), c))
            token = await run_in_threadpool(exchanged, code)
            token_store(who).save(token)
        except (auth.AuthError, HTTPException) as failure:
            text = failure.detail if isinstance(failure, HTTPException) else str(failure)
            return page("Could not finish the login", text, 502)
        return page("Upstox connected", "Today's token is saved. The price feed starts by itself at the next market open.")

    return pending
