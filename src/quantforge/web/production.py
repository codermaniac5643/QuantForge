# src/quantforge/web/production.py
"""
Running on a host (Render) instead of this Mac. Off unless QUANTFORGE_PUBLIC_HOST is set.

When on:
  - the server listens on 0.0.0.0:$PORT, because the host's proxy must reach it, and the proxy
    is the only way in: it ends the HTTPS connection and sets X-Forwarded-Proto;
  - only requests addressed to the public host name are answered (the Host check);
  - the sign-in cookies get the Secure flag, so a browser never sends them over plain http;
  - background work (the morning data update, the price feed) is run by the server itself.

Locally nothing changes: 127.0.0.1 only, plain http, nothing in the background.
"""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Production:
    host: str                 # the public name, e.g. quantforge.onrender.com
    port: int
    admin_user: str | None
    admin_password: str | None

    @property
    def base_url(self) -> str:
        return f"https://{self.host}"


def from_env(env: dict[str, str] | None = None) -> Production | None:
    env = os.environ if env is None else env
    host = (env.get("QUANTFORGE_PUBLIC_HOST") or "").strip().lower()
    if not host:
        return None
    if "/" in host or " " in host or ":" in host:
        raise ValueError("QUANTFORGE_PUBLIC_HOST is a bare host name such as quantforge.onrender.com")
    try:
        port = int(env.get("PORT", "10000"))
    except ValueError as error:
        raise ValueError("PORT must be a number") from error
    return Production(host=host, port=port, admin_user=env.get("QUANTFORGE_ADMIN_USER") or None,
                      admin_password=env.get("QUANTFORGE_ADMIN_PASSWORD") or None)
