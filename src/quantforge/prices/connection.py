# src/quantforge/prices/connection.py
"""The real network pieces: ask Upstox for a websocket address, then connect to it."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from contextlib import asynccontextmanager

import httpx

from quantforge.prices.auth import AuthError, TokenExpired
from quantforge.prices.config import UpstoxUrls


def authorize_feed(urls: UpstoxUrls, token: str, client: httpx.Client | None = None) -> str:
    own = client is None
    client = client or httpx.Client(timeout=urls.timeout_seconds)
    try:
        response = client.get(urls.feed_authorize_url,
                              headers={"Authorization": f"Bearer {token}", "Accept": "application/json"})
    except httpx.HTTPError as error:
        raise AuthError(f"could not reach Upstox: {type(error).__name__}") from error
    finally:
        if own:
            client.close()
    if response.status_code == 401:
        raise TokenExpired("Upstox refused the token")
    if response.status_code != 200:
        raise AuthError(f"Upstox would not open the feed (HTTP {response.status_code})")
    try:
        address = response.json()["data"]["authorized_redirect_uri"]
    except (ValueError, KeyError, TypeError) as error:
        raise AuthError("Upstox's reply had no feed address") from error
    if not isinstance(address, str) or not address.startswith("wss://"):
        raise AuthError("Upstox's feed address was not a secure websocket address")
    return address


def make_connect(urls: UpstoxUrls, get_token: Callable[[], str | None]) -> Callable[[], object]:
    """A function returning an async context manager that yields a connected websocket."""

    @asynccontextmanager
    async def connect():
        import websockets

        token = get_token()
        if not token:
            raise TokenExpired("no Upstox token saved")
        address = await asyncio.to_thread(authorize_feed, urls, token)
        async with websockets.connect(address, additional_headers={"Authorization": f"Bearer {token}"},
                                      max_size=4_000_000, open_timeout=urls.timeout_seconds) as socket:
            yield socket

    return connect
