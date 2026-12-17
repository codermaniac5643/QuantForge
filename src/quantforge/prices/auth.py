# src/quantforge/prices/auth.py
"""
Upstox login. The access token lasts one day, so this is a daily step.

    login_url()          the Upstox page you open in a browser
    capture_code(...)    a one-shot local server that catches the redirect
    exchange_code(...)   the code becomes a token
    TokenStore           the token on disk, readable by the owner only

The token is kept in its own file (prices_data/upstox_token.json, git-ignored), never
written into .env. The redirect carries a random `state` that must come back unchanged.
"""

from __future__ import annotations

import json
import os
import secrets
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

import httpx

from quantforge.prices.config import UpstoxUrls


class AuthError(Exception):
    pass


class TokenExpired(AuthError):
    """Upstox refused the token (HTTP 401): log in again."""


@dataclass(frozen=True)
class AppCredentials:
    api_key: str
    api_secret: str
    redirect_uri: str

    @classmethod
    def from_settings(cls, settings) -> "AppCredentials":
        missing = [name for name, value in (("UPSTOX_API_KEY", settings.upstox_api_key),
                                            ("UPSTOX_API_SECRET", settings.upstox_api_secret),
                                            ("UPSTOX_REDIRECT_URI", settings.upstox_redirect_uri)) if not value]
        if missing:
            raise AuthError(f"add {', '.join(missing)} to your .env file")
        redirect = urlparse(settings.upstox_redirect_uri)
        local = redirect.scheme == "http" and redirect.hostname in ("127.0.0.1", "localhost")
        hosted = (redirect.scheme == "https" and redirect.hostname not in (None, "127.0.0.1", "localhost")
                  and redirect.path == "/prices/callback")
        if not (local or hosted):
            raise AuthError("UPSTOX_REDIRECT_URI must be a local http address such as "
                            "http://127.0.0.1:8000/callback (the login runs a small server on your Mac), "
                            "or the https address of the hosted app, https://<host>/prices/callback")
        return cls(settings.upstox_api_key, settings.upstox_api_secret, settings.upstox_redirect_uri)


def new_state() -> str:
    return secrets.token_urlsafe(24)


def login_url(urls: UpstoxUrls, creds: AppCredentials, state: str) -> str:
    return (f"{urls.login_url}?response_type=code&client_id={quote(creds.api_key, safe='')}"
            f"&redirect_uri={quote(creds.redirect_uri, safe='')}&state={quote(state, safe='')}")


# ── Token on disk ────────────────────────────────────────────────────────────

class TokenStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def save(self, token: str, now: datetime | None = None) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        body = json.dumps({"access_token": token,
                           "saved_at": (now or datetime.now(timezone.utc)).isoformat()})
        handle, temp = tempfile.mkstemp(dir=self.path.parent, prefix=".token-")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as out:
                out.write(body)
            os.chmod(temp, 0o600)
            os.replace(temp, self.path)
        except BaseException:
            Path(temp).unlink(missing_ok=True)
            raise

    def load(self) -> str | None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            token = data["access_token"]
        except (OSError, ValueError, KeyError, TypeError):
            return None
        return token if isinstance(token, str) and token else None

    def saved_at(self) -> datetime | None:
        try:
            return datetime.fromisoformat(json.loads(self.path.read_text(encoding="utf-8"))["saved_at"])
        except (OSError, ValueError, KeyError, TypeError):
            return None


# ── Talking to Upstox ────────────────────────────────────────────────────────

def exchange_code(urls: UpstoxUrls, creds: AppCredentials, code: str,
                  client: httpx.Client | None = None) -> str:
    own = client is None
    client = client or httpx.Client(timeout=urls.timeout_seconds)
    try:
        response = client.post(urls.token_url, headers={"Accept": "application/json"}, data={
            "code": code, "client_id": creds.api_key, "client_secret": creds.api_secret,
            "redirect_uri": creds.redirect_uri, "grant_type": "authorization_code"})
    except httpx.HTTPError as error:
        raise AuthError(f"could not reach Upstox: {type(error).__name__}") from error
    finally:
        if own:
            client.close()
    if response.status_code != 200:
        # Not echoing the body: it can repeat the code or the secret.
        raise AuthError(f"Upstox refused the login code (HTTP {response.status_code})")
    try:
        token = response.json()["access_token"]
    except (ValueError, KeyError, TypeError) as error:
        raise AuthError("Upstox's reply had no access token") from error
    if not isinstance(token, str) or not token:
        raise AuthError("Upstox's reply had no access token")
    return token


def token_is_valid(urls: UpstoxUrls, token: str, client: httpx.Client | None = None) -> bool | None:
    """True/False from Upstox; None when Upstox could not be reached (unknown)."""
    own = client is None
    client = client or httpx.Client(timeout=urls.timeout_seconds)
    try:
        response = client.get(urls.profile_url, headers={"Authorization": f"Bearer {token}",
                                                         "Accept": "application/json"})
    except httpx.HTTPError:
        return None
    finally:
        if own:
            client.close()
    if response.status_code == 200:
        return True
    if response.status_code == 401:
        return False
    return None


# ── The one-shot local server ────────────────────────────────────────────────

def capture_code(redirect_uri: str, state: str, timeout: float,
                 on_listening=lambda: None) -> str:
    """
    Listen on the redirect address (this Mac only) until Upstox sends the browser back
    with ?code=...&state=<ours>. Anything else gets a 404 and is ignored.
    """
    target = urlparse(redirect_uri)
    result: dict[str, str] = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 - http.server naming
            parsed = urlparse(self.path)
            if parsed.path != target.path:
                self._reply(404, "Not found")
                return
            query = parse_qs(parsed.query)
            code, got = query.get("code", [None])[0], query.get("state", [None])[0]
            if not code or not got or not secrets.compare_digest(got, state):
                self._reply(400, "Login not accepted: wrong or missing code or state. Start again.")
                return
            result["code"] = code
            self._reply(200, "Login received. You can close this tab and go back to the terminal.")

        def _reply(self, status: int, text: str) -> None:
            body = f"<h3>{text}</h3>".encode()
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            pass

    try:
        server = HTTPServer(("127.0.0.1", target.port or 80), Handler)
    except OSError as error:
        raise AuthError(f"cannot listen on port {target.port}: {error}") from error
    server.timeout = 1.0
    on_listening()
    deadline = time.monotonic() + timeout
    try:
        while "code" not in result and time.monotonic() < deadline:
            server.handle_request()
    finally:
        server.server_close()
    if "code" not in result:
        raise AuthError("no login arrived before the time ran out")
    return result["code"]
