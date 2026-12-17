# src/quantforge/web/auth.py
"""
Sign-in for every page and API of the local web service.

Order of checks on each request:
  1. Host must be 127.0.0.1 or localhost (blocks DNS-rebinding: a web page that points its own
     domain at 127.0.0.1 cannot reach this server).
  2. Public: the sign-in page, POST /api/auth/login, POST /api/auth/signup (refused unless
     allow_signup is on) and GET /api/auth/options. Everything else needs a valid session:
     the qf_session cookie (HttpOnly, SameSite=Strict) or an "Authorization: Bearer" header.
  3. A change (POST, PUT, PATCH, DELETE) made with the cookie must carry X-CSRF-Token equal to
     the session's CSRF value (the page reads it from the qf_csrf cookie). Bearer calls are not
     sent by browsers on their own, so they need no CSRF token.
Unauthenticated API calls get 401; pages redirect to /signin/?next=<page>.
"""

from __future__ import annotations

import hmac
import json
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from quantforge.auth.service import AuthError, AuthService, SignIn
from quantforge.web.workspace import CURRENT_USER

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
PUBLIC_EXACT = {"/api/auth/login", "/api/auth/signup", "/api/auth/options", "/signin", "/signin/",
                "/api/auth/sso/start", "/api/auth/sso/callback",
                "/welcome", "/welcome/", "/prices/callback", "/api/plans"}
PUBLIC_PREFIX = ("/signin/", "/welcome/")
CSRF_HEADER = "x-csrf-token"


def _host_allowed(request: Request, allowed: set[str]) -> bool:
    host = (request.headers.get("host") or "").rsplit(":", 1)[0].strip("[]").lower()
    return host in allowed


def _safe_next(target: str | None) -> str:
    """Only a path on this server: never //other.site or a full URL."""
    if not target or not target.startswith("/") or target.startswith("//") or "\\" in target:
        return "/"
    return target


def _token(request: Request, cookie: str) -> tuple[str | None, bool]:
    """(token, came from the cookie)."""
    header = request.headers.get("authorization") or ""
    if header.lower().startswith("bearer "):
        return header[7:].strip(), False
    return request.cookies.get(cookie), True


def install(app: FastAPI, service: AuthService, signin_dir: Path, extra_hosts: set[str] = frozenset(),
            secure_cookies: bool = False, sso=None) -> None:
    """`sso` is (SsoSettings, OidcClient) to turn on "Continue with single sign-on", or None for password only."""
    settings = service.settings
    allowed = {h.lower() for h in settings.allowed_hosts} | set(extra_hosts)

    def clear(response: Response) -> Response:
        for name in (settings.session_cookie, settings.csrf_cookie):
            response.delete_cookie(name, path="/", samesite="strict", secure=secure_cookies, httponly=name == settings.session_cookie)
        return response

    def refuse(request: Request, error: AuthError) -> Response:
        if request.url.path.startswith("/api/"):
            return clear(JSONResponse({"detail": str(error)}, status_code=error.status))
        if request.url.path == "/":
            # A first-time visitor sees what QuantForge is before being asked to sign in.
            return clear(RedirectResponse("/welcome/", status_code=303))
        target = _safe_next(request.url.path + (f"?{request.url.query}" if request.url.query else ""))
        return clear(RedirectResponse(f"/signin/?next={target}", status_code=303))

    @app.middleware("http")
    async def require_sign_in(request: Request, call_next):
        if not _host_allowed(request, allowed):
            return JSONResponse({"detail": "unknown host"}, status_code=400)
        path = request.url.path
        if path in PUBLIC_EXACT or path.startswith(PUBLIC_PREFIX):
            return await call_next(request)
        token, from_cookie = _token(request, settings.session_cookie)
        if not token:
            return refuse(request, AuthError("not signed in"))
        try:
            principal = await run_in_threadpool(service.check, token)
        except AuthError as error:
            return refuse(request, error)
        if from_cookie and request.method not in SAFE_METHODS:
            sent = request.headers.get(CSRF_HEADER) or ""
            if not hmac.compare_digest(sent.encode(), principal.csrf.encode()):
                return JSONResponse({"detail": "missing or wrong CSRF token: reload the page"}, status_code=403)
        request.state.user = principal
        CURRENT_USER.set(principal.username)       # from here on, this request sees only this person's data
        return await call_next(request)

    async def credentials(request: Request) -> tuple[str, str] | Response:
        """The username and password a sign-in or sign-up sent, or the refusal to answer with."""
        origin = request.headers.get("origin")
        if origin and origin.split("://", 1)[-1].rsplit(":", 1)[0].lower() not in allowed:
            return JSONResponse({"detail": "sign-in from another site is refused"}, status_code=403)
        if not (request.headers.get("content-type") or "").startswith("application/json"):
            return JSONResponse({"detail": "send JSON"}, status_code=415)
        body = await request.body()
        if len(body) > 10_000:
            return JSONResponse({"detail": "too large"}, status_code=413)
        try:
            data = json.loads(body)
            who = data.get("username") or data.get("email")      # sign in with either (sign-up always sends a username)
            if not who:
                raise KeyError("username")
            return str(who), str(data["password"])
        except (ValueError, KeyError, TypeError):
            return JSONResponse({"detail": "send username and password"}, status_code=400)

    @app.post("/api/auth/login")
    async def login(request: Request) -> Response:
        sent = await credentials(request)
        if isinstance(sent, Response):
            return sent
        try:
            done = await run_in_threadpool(service.sign_in, *sent, request.headers.get("user-agent"))
        except AuthError as error:
            return JSONResponse({"detail": str(error)}, status_code=error.status)
        return signed_in(done)

    @app.post("/api/auth/signup")
    async def signup(request: Request) -> Response:
        sent = await credentials(request)
        if isinstance(sent, Response):
            return sent
        email = None
        try:
            email = json.loads(await request.body()).get("email")      # optional
            if email is not None and not isinstance(email, str):
                raise AuthError("that does not look like an email address", 400)
            done = await run_in_threadpool(service.sign_up, *sent, request.headers.get("user-agent"), email)
        except AuthError as error:
            return JSONResponse({"detail": str(error)}, status_code=error.status)
        return signed_in(done)

    @app.get("/api/auth/options")
    def options() -> dict:
        """What the sign-in page needs before anyone is signed in."""
        return {"signup": settings.allow_signup, "min_password_length": settings.min_password_length,
                "sso": sso is not None}

    def signed_in(done: SignIn) -> Response:
        return set_cookies(done, JSONResponse({"username": done.username, "expires_at": done.expires_at.isoformat()}))

    def set_cookies(done: SignIn, response: Response) -> Response:
        age = int(settings.session_hours * 3600)
        # Secure on a host behind HTTPS; on 127.0.0.1 it is plain http, where a Secure cookie would not be sent.
        # SameSite=Strict keeps other sites from sending it either way.
        response.set_cookie(settings.session_cookie, done.token, max_age=age, httponly=True, samesite="strict",
                            path="/", secure=secure_cookies)
        response.set_cookie(settings.csrf_cookie, done.csrf, max_age=age, httponly=False, samesite="strict",
                            path="/", secure=secure_cookies)
        return response

    if sso is not None:
        from quantforge.web import sso as sso_module

        sso_module.install(app, service, sso[0], sso[1], secure_cookies=secure_cookies,
                           open_session=set_cookies, safe_next=_safe_next)

    @app.post("/api/auth/logout")
    async def logout(request: Request) -> Response:
        await run_in_threadpool(service.sign_out, request.state.user)
        return clear(JSONResponse({"signed_out": True}))

    @app.get("/api/auth/me")
    def me(request: Request) -> dict:
        user = request.state.user
        return {"username": user.username, "expires_at": user.expires_at.isoformat(),
                "email": service.email_of(user.username), "is_admin": service.is_admin(user.username)}

    app.mount("/signin", StaticFiles(directory=signin_dir, html=True), name="signin")
