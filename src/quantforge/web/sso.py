# src/quantforge/web/sso.py
"""
"Continue with single sign-on": QuantForge as a client of the central OAuth/OIDC server
(the oauth-sso-server project). QuantForge never sees that server's passwords.

The steps (Authorization Code flow with PKCE, plus OpenID Connect):
  1. GET /api/auth/sso/start      (?prompt=select_account|login, default select_account: the central server
                                  asks which account to use) Make three random values: `state` (proves the way back is ours),
                                  `nonce` (goes into the id_token, stops replays) and a PKCE
                                  `verifier`. Keep them in a short-lived signed cookie, then send the
                                  browser to the central server's /oauth/authorize.
  2. GET /api/auth/sso/callback   The server sends the person back here with ?code&state. Check the
                                  state, swap the code for tokens (server to server, with the client
                                  secret and the PKCE verifier), then VERIFY the id_token: signature
                                  from the server's published keys, issuer, audience, expiry, nonce.
  3. Only then a normal QuantForge session is opened (the same cookies as a password sign-in).

The state cookie is SameSite=Lax (not Strict like the session): the person arrives here by a redirect
from another site, and a Strict cookie would not be sent on that navigation.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import html
import logging
import secrets
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlencode

import httpx
import jwt
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from starlette.concurrency import run_in_threadpool

from quantforge.auth.service import AuthError, AuthService

log = logging.getLogger("quantforge.sso")

STATE_COOKIE = "qf_sso"
STATE_SECONDS = 600
KEYS_SECONDS = 600
SCOPE = "openid profile email"
PROMPTS = ("select_account", "login")
PROVIDERS = ("google", "github")     # the central server's sign-in methods a person may pick on our page


@dataclass(frozen=True)
class SsoSettings:
    issuer: str
    client_id: str
    client_secret: str
    redirect_uri: str


class SsoError(Exception):
    """A single sign-on step failed. `code` is a short word the sign-in page turns into a sentence."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(detail or code)
        self.code = code


def load_sso_settings(root: Path, environ: dict[str, str] | None = None) -> SsoSettings | None:
    """From SSO_* in the environment or the project's .env. None when not (fully) set: the feature is then off."""
    import os

    from dotenv import dotenv_values

    values = {**dotenv_values(root / ".env"), **(os.environ if environ is None else environ)}
    wanted = [values.get(name) for name in ("SSO_ISSUER", "SSO_CLIENT_ID", "SSO_CLIENT_SECRET", "SSO_REDIRECT_URI")]
    if not all(wanted):
        return None
    issuer, client_id, client_secret, redirect_uri = wanted
    return SsoSettings(issuer.rstrip("/"), client_id, client_secret, redirect_uri)


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


class OidcClient:
    """Talks to the central server. `http` can be replaced in tests."""

    def __init__(self, cfg: SsoSettings, http: httpx.Client | None = None, clock=time.time) -> None:
        self.cfg = cfg
        self._http = http or httpx.Client(timeout=10, follow_redirects=False)
        self._clock = clock
        self._discovery: dict | None = None
        self._keys: tuple[float, dict] | None = None

    def discovery(self) -> dict:
        if self._discovery is None:
            found = self._get_json(f"{self.cfg.issuer}/.well-known/openid-configuration")
            if found.get("issuer") != self.cfg.issuer:
                raise SsoError("server", "the server names a different issuer than SSO_ISSUER")
            self._discovery = found
        return self._discovery

    def authorize_url(self, state: str, nonce: str, verifier: str, provider: str | None = None,
                      prompt: str | None = None) -> str:
        """`provider` (google or github) sends the person straight to it, skipping the central login page.
        `prompt` = select_account (ask which account to use) or login (ask for credentials again)."""
        challenge = _b64(hashlib.sha256(verifier.encode("ascii")).digest())
        query = urlencode({
            "response_type": "code", "client_id": self.cfg.client_id, "redirect_uri": self.cfg.redirect_uri,
            "scope": SCOPE, "state": state, "nonce": nonce,
            "code_challenge": challenge, "code_challenge_method": "S256",
            **({"provider": provider} if provider in PROVIDERS else {}),
            **({"prompt": prompt} if prompt in PROMPTS else {}),
        })
        return f"{self.discovery()['authorization_endpoint']}?{query}"

    def exchange(self, code: str, verifier: str) -> str:
        """Trade the one-time code for tokens and return the id_token."""
        try:
            response = self._http.post(
                self.discovery()["token_endpoint"], auth=(self.cfg.client_id, self.cfg.client_secret),
                data={"grant_type": "authorization_code", "code": code, "redirect_uri": self.cfg.redirect_uri,
                      "code_verifier": verifier})
        except httpx.HTTPError as error:
            raise SsoError("server", f"token request failed: {error.__class__.__name__}") from None
        body = response.json() if response.headers.get("content-type", "").startswith("application/json") else {}
        if response.status_code != 200 or not isinstance(body.get("id_token"), str):
            raise SsoError("exchange", f"token endpoint answered {response.status_code} {body.get('error', '')}")
        return body["id_token"]

    def verify(self, id_token: str, nonce: str) -> dict:
        """The id_token's claims, only if the signature, issuer, audience, expiry and nonce are all right."""
        try:
            header = jwt.get_unverified_header(id_token)
        except jwt.PyJWTError:
            raise SsoError("token", "not a JWT") from None
        if header.get("alg") != "RS256":
            raise SsoError("token", f"unexpected algorithm {header.get('alg')}")
        key = self._key(header.get("kid"))
        try:
            claims = jwt.decode(id_token, key, algorithms=["RS256"], audience=self.cfg.client_id,
                                issuer=self.cfg.issuer, options={"require": ["exp", "iat", "iss", "aud", "sub"]})
        except jwt.PyJWTError as error:
            raise SsoError("token", f"id_token rejected: {error.__class__.__name__}") from None
        if not hmac.compare_digest(str(claims.get("nonce", "")), nonce):
            raise SsoError("token", "nonce does not match")
        return claims

    # ── keys ────────────────────────────────────────────────────────────────

    def _key(self, kid: str | None):
        for refresh in (False, True):               # a new key after rotation: fetch once more, then give up
            jwks = self._jwks(refresh)
            for entry in jwks.get("keys", []):
                if entry.get("kid") == kid:
                    return jwt.PyJWK.from_dict(entry).key
        raise SsoError("token", "no published key matches the token")

    def _jwks(self, refresh: bool) -> dict:
        now = self._clock()
        if refresh or self._keys is None or now - self._keys[0] > KEYS_SECONDS:
            self._keys = (now, self._get_json(self.discovery()["jwks_uri"]))
        return self._keys[1]

    def _get_json(self, url: str) -> dict:
        try:
            response = self._http.get(url)
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise SsoError("server", f"could not read {url}: {error.__class__.__name__}") from None


def install(app: FastAPI, service: AuthService, cfg: SsoSettings, client: OidcClient, *, secure_cookies: bool,
            open_session, safe_next) -> None:
    """Adds the two routes. `open_session(done, response)` sets the QuantForge cookies on a response."""
    secret = service._secret

    def pack(data: dict) -> str:
        return jwt.encode({**data, "aud": "qf-sso", "exp": int(time.time()) + STATE_SECONDS}, secret, algorithm="HS256")

    def unpack(token: str | None) -> dict | None:
        if not token:
            return None
        try:
            return jwt.decode(token, secret, algorithms=["HS256"], audience="qf-sso")
        except jwt.PyJWTError:
            return None

    def finish(path: str, response: Response | None = None) -> Response:
        response = response or RedirectResponse(path, status_code=303)
        response.delete_cookie(STATE_COOKIE, path="/api/auth/sso", samesite="lax", secure=secure_cookies, httponly=True)
        return response

    def arrive(path: str, done=None) -> Response:
        """Finish a sign-in (or a link) by landing on `path`.

        Not a 303 redirect: the session cookie is SameSite=Strict, and a browser does not send a Strict cookie
        on a request that is the end of a redirect chain which began on another site (here: our server ->
        central server -> Google/GitHub -> back). The very next request would arrive WITHOUT the new session
        and bounce to the sign-in page. A tiny page that then navigates by itself is a new, same-site
        navigation, so the cookie goes along."""
        target = html.escape(path, quote=True)
        page = HTMLResponse(
            f'<!doctype html><meta charset="utf-8"><meta http-equiv="refresh" content="0;url={target}">'
            f'<title>Signing you in</title><p>Signing you in&hellip; <a href="{target}">continue</a></p>')
        if done is not None:
            open_session(done, page)
        return finish("", page)

    def fail(code: str) -> Response:
        return finish(f"/signin/?sso_error={code}")

    @app.get("/api/auth/sso/start")
    async def start(request: Request, next: str | None = None, link: int = 0, provider: str | None = None,
                    prompt: str | None = None) -> Response:
        link_user = None
        if link:
            # Linking is done by someone already signed in: it attaches the central account to THEIR user.
            token = request.cookies.get(service.settings.session_cookie)
            try:
                link_user = (await run_in_threadpool(service.check, token)).username if token else None
            except AuthError:
                link_user = None
            if link_user is None:
                return RedirectResponse(f"/signin/?next={safe_next(request.url.path)}", status_code=303)
        state, nonce, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(24), secrets.token_urlsafe(48)
        try:
            # Default prompt: when someone is already signed in at the central server it asks "continue as <you> /
            # use a different account" instead of silently reusing that sign-in. Unknown values are dropped.
            chosen = provider if provider in PROVIDERS else None
            # A Google/GitHub button means "go straight there": `login` drops any sign-in left on the central
            # server, so there is no "continue as ..." page and no central login page, only the provider's own
            # account picker. The plain button asks which account to use (select_account).
            asked = prompt if prompt in PROMPTS else ("login" if chosen else "select_account")
            target = await run_in_threadpool(client.authorize_url, state, nonce, verifier, chosen, asked)
        except SsoError as error:
            log.warning("sso start failed: %s", error)
            return fail(error.code)
        response = RedirectResponse(target, status_code=303)
        response.set_cookie(STATE_COOKIE, pack({"state": state, "nonce": nonce, "verifier": verifier,
                                                "next": safe_next(next), "link": link_user}),
                            max_age=STATE_SECONDS, httponly=True, samesite="lax", path="/api/auth/sso",
                            secure=secure_cookies)
        return response

    @app.get("/api/auth/sso/callback")
    async def callback(request: Request, code: str | None = None, state: str | None = None,
                       error: str | None = None) -> Response:
        saved = unpack(request.cookies.get(STATE_COOKIE))
        if saved is None or not state or not hmac.compare_digest(str(saved["state"]), state):
            return fail("state")                       # not started here, expired, or tampered with
        if error or not code:
            return fail("denied")
        try:
            id_token = await run_in_threadpool(client.exchange, code, saved["verifier"])
            claims = await run_in_threadpool(client.verify, id_token, saved["nonce"])
            email = claims.get("email")
            agent = request.headers.get("user-agent")
            if saved.get("link"):
                await run_in_threadpool(service.link_sso, saved["link"], cfg.issuer, str(claims["sub"]), email)
                return arrive("/")
            done = await run_in_threadpool(service.sign_in_sso, cfg.issuer, str(claims["sub"]), email, agent)
        except SsoError as problem:
            log.warning("sso callback failed: %s", problem)
            return fail(problem.code)
        except AuthError as problem:
            log.info("sso refused: %s", problem)
            return fail("account" if problem.status in (400, 403, 409) else "busy")
        return arrive(saved.get("next") or "/", done)
