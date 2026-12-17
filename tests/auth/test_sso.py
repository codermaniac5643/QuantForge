"""Single sign-on through the central OAuth/OIDC server, tested against a FAKE server
(httpx.MockTransport + a throwaway RSA key). Nothing here touches the network."""

from __future__ import annotations

import base64
import hashlib
import json
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from sqlalchemy import select

from quantforge.auth.service import AuthError
from quantforge.database.models.auth import WebAuthEventRecord, WebIdentityRecord, WebUserRecord
from quantforge.web.server import create_app
from quantforge.web.sso import OidcClient, SsoSettings, load_sso_settings
from tests.conftest import TEST_PASSWORD, TEST_USER

ROOT = Path(__file__).resolve().parents[2]
ISSUER = "http://central.test"
CLIENT_ID, CLIENT_SECRET = "qf-client", "qf-secret"
REDIRECT = "http://testserver/api/auth/sso/callback"
CFG = SsoSettings(ISSUER, CLIENT_ID, CLIENT_SECRET, REDIRECT)


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


class FakeCentralServer:
    """Plays the OAuth server: discovery, keys, authorize bookkeeping and the token endpoint."""

    def __init__(self) -> None:
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.kid = "key-1"
        self.sub, self.email, self.email_verified = "user-abc", "ada@example.test", True
        self.claims_override: dict = {}
        self.codes: dict[str, dict] = {}
        self.token_calls = 0

    def jwks(self) -> dict:
        jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key()))
        return {"keys": [{**jwk, "kid": self.kid, "alg": "RS256", "use": "sig"}]}

    def id_token(self, nonce: str, audience: str = CLIENT_ID) -> str:
        now = int(time.time())
        claims = {"iss": ISSUER, "aud": audience, "sub": self.sub, "iat": now, "exp": now + 600, "nonce": nonce,
                  "email": self.email, "email_verified": self.email_verified, **self.claims_override}
        return jwt.encode({k: v for k, v in claims.items() if v is not None}, self.key, algorithm="RS256",
                          headers={"kid": self.kid})

    def handler(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.endswith("/.well-known/openid-configuration"):
            return httpx.Response(200, json={
                "issuer": ISSUER, "authorization_endpoint": f"{ISSUER}/oauth/authorize",
                "token_endpoint": f"{ISSUER}/oauth/token", "jwks_uri": f"{ISSUER}/oauth/jwks"})
        if url.endswith("/oauth/jwks"):
            return httpx.Response(200, json=self.jwks())
        if url.endswith("/oauth/token"):
            self.token_calls += 1
            form = parse_qs(request.content.decode())
            expected = "Basic " + base64.b64encode(f"{CLIENT_ID}:{CLIENT_SECRET}".encode()).decode()
            pending = self.codes.pop(form["code"][0], None)
            ok = (request.headers.get("authorization") == expected and pending is not None
                  and _b64(hashlib.sha256(form["code_verifier"][0].encode()).digest()) == pending["challenge"])
            if not ok:
                return httpx.Response(400, json={"error": "invalid_grant"})
            return httpx.Response(200, json={"access_token": "x", "token_type": "Bearer",
                                             "id_token": self.id_token(pending["nonce"])})
        return httpx.Response(404)

    def approve(self, authorize_url: str) -> str:
        """The person logs in at the central server: returns the redirect back to QuantForge."""
        query = parse_qs(urlparse(authorize_url).query)
        code = f"code-{len(self.codes)}-{time.time_ns()}"
        self.codes[code] = {"challenge": query["code_challenge"][0], "nonce": query["nonce"][0]}
        return f"{REDIRECT}?code={code}&state={query['state'][0]}"


@pytest.fixture
def central():
    return FakeCentralServer()


@pytest.fixture
def web(auth_service, tmp_path, central):
    auth_service.settings.allow_signup = True            # like config/auth.json in this checkout
    (tmp_path / "accounts").mkdir()
    oidc = OidcClient(CFG, http=httpx.Client(transport=httpx.MockTransport(central.handler)))
    app = create_app(ROOT, data_dir=tmp_path, accounts_dir=tmp_path / "accounts", auth=auth_service,
                     extra_hosts={"testserver"}, sso=(CFG, oidc))
    return TestClient(app, follow_redirects=False)


def _start(web, central, **params):
    response = web.get("/api/auth/sso/start", params=params)
    assert response.status_code == 303, response.text
    return response.headers["location"]


def _lands_on(response) -> str:
    """Where a finished sign-in sends the browser: a page with a meta refresh, not a redirect (see sso.arrive)."""
    import re
    return re.search(r'http-equiv="refresh" content="0;url=([^"]*)"', response.text).group(1).replace("&amp;", "&")


def _login(web, central, **params):
    """Whole round trip: start, approve at the fake server, come back. Returns the callback response."""
    back = central.approve(_start(web, central, **params))
    return web.get(back)


# ── the happy path ───────────────────────────────────────────────────────────

def test_options_say_single_sign_on_is_on(web):
    assert web.get("/api/auth/options").json()["sso"] is True


def test_a_new_person_gets_an_account_and_a_session(web, central, session_factory):
    start = _start(web, central)
    query = parse_qs(urlparse(start).query)
    assert start.startswith(f"{ISSUER}/oauth/authorize?")
    assert query["code_challenge_method"] == ["S256"] and query["scope"] == ["openid profile email"]
    assert query["client_id"] == [CLIENT_ID] and query["redirect_uri"] == [REDIRECT]
    assert query["prompt"] == ["select_account"], "the person is asked which account to use"

    done = web.get(central.approve(start))
    assert done.status_code == 200 and _lands_on(done) == "/"
    assert web.cookies.get("qf_session") and web.cookies.get("qf_csrf")
    assert web.get("/api/auth/me").json()["email"] == "ada@example.test"

    with session_factory() as db:
        user = db.scalar(select(WebUserRecord).where(WebUserRecord.email == "ada@example.test"))
        ident = db.scalar(select(WebIdentityRecord).where(WebIdentityRecord.user_id == user.id))
    assert user.username == "ada" and not user.is_admin
    assert (ident.issuer, ident.subject) == (ISSUER, "user-abc")


def test_the_same_person_signs_in_to_the_same_account_even_if_their_email_changes(web, central, session_factory):
    _login(web, central)
    web.cookies.clear()
    central.email = "ada.new@example.test"
    assert _login(web, central).status_code == 200
    with session_factory() as db:
        assert len(db.scalars(select(WebIdentityRecord)).all()) == 1


def test_next_page_is_kept_and_made_safe(web, central):
    assert _lands_on(_login(web, central, next="/app/")) == "/app/"
    web.cookies.clear()
    central.sub = "someone-else"
    central.email = "b@example.test"
    assert _lands_on(_login(web, central, next="//evil.test")) == "/"


# ── what must be refused ─────────────────────────────────────────────────────

def test_a_callback_without_our_state_cookie_is_refused(web, central):
    back = central.approve(_start(web, central))
    web.cookies.clear()                                  # e.g. a link sent to someone else
    refused = web.get(back)
    assert refused.headers["location"] == "/signin/?sso_error=state"
    assert "qf_session" not in web.cookies


def test_a_wrong_state_is_refused(web, central):
    back = central.approve(_start(web, central))
    assert web.get(back.replace("state=", "state=x")).headers["location"].endswith("sso_error=state")


@pytest.mark.parametrize("change", [
    {"aud": "another-app"},                              # a token made for a different client
    {"iss": "http://evil.test"},
    {"exp": 1},                                          # expired
    {"nonce": "replayed"},                               # not the nonce we sent
])
def test_a_bad_id_token_never_signs_anyone_in(web, central, change):
    central.claims_override = change
    refused = _login(web, central)
    assert refused.headers["location"] == "/signin/?sso_error=token"
    assert "qf_session" not in web.cookies


def test_a_forged_signature_is_refused(web, central):
    forger = FakeCentralServer()                          # a different private key, same kid
    back = central.approve(_start(web, central))
    token_before = central.id_token
    central.id_token = lambda nonce, audience=CLIENT_ID: forger.id_token(nonce, audience)
    assert web.get(back).headers["location"].endswith("sso_error=token")
    central.id_token = token_before


def test_a_code_cannot_be_swapped_without_the_pkce_verifier(central):
    client = OidcClient(CFG, http=httpx.Client(transport=httpx.MockTransport(central.handler)))
    url = client.authorize_url("s", "n", "the-real-verifier-0123456789")
    central.approve(url)
    code = next(iter(central.codes))
    with pytest.raises(Exception, match="400"):
        client.exchange(code, "a-different-verifier-0123456789")


def test_denied_at_the_central_server(web, central):
    _start(web, central)
    assert web.get("/api/auth/sso/callback", params={"error": "access_denied", "state": "x"}).headers[
        "location"].endswith("sso_error=state")


def test_an_existing_email_is_not_taken_over(web, central, auth_service, session_factory):
    """Local emails are unverified, so single sign-on must never attach itself to an account by email."""
    auth_service.add_user("victim", "a long victim password", email="ada@example.test")
    refused = _login(web, central)
    assert refused.headers["location"] == "/signin/?sso_error=account"
    assert "qf_session" not in web.cookies
    with session_factory() as db:
        assert db.scalars(select(WebIdentityRecord)).all() == []


def test_a_disabled_account_cannot_sign_in_with_sso(web, central, auth_service):
    _login(web, central)
    web.cookies.clear()
    auth_service.set_disabled("ada", True)
    assert _login(web, central).headers["location"].endswith("sso_error=account")


def test_sign_up_off_blocks_new_sso_accounts(web, central, auth_service):
    auth_service.settings.allow_signup = False
    assert _login(web, central).headers["location"].endswith("sso_error=account")


def test_sso_passwords_are_unusable(web, central, auth_service):
    _login(web, central)
    with pytest.raises(AuthError):
        auth_service.sign_in("ada", "")
    with pytest.raises(AuthError):
        auth_service.sign_in("ada@example.test", "password1234")


# ── linking an existing account ──────────────────────────────────────────────

def test_a_signed_in_user_can_link_single_sign_on(web, central, session_factory):
    assert web.post("/api/auth/login", json={"username": TEST_USER, "password": TEST_PASSWORD}).status_code == 200
    done = _login(web, central, link=1)
    assert done.status_code == 200
    assert web.get("/api/auth/me").json()["username"] == TEST_USER

    web.cookies.clear()                                   # now single sign-on leads to the SAME account
    assert _login(web, central).status_code == 200
    assert web.get("/api/auth/me").json()["username"] == TEST_USER
    with session_factory() as db:
        assert len(db.scalars(select(WebUserRecord).where(WebUserRecord.email == "ada@example.test"))
                   .all()) == 0, "no second account was made"


def test_linking_needs_a_signed_in_user(web):
    assert web.get("/api/auth/sso/start", params={"link": 1}).headers["location"].startswith("/signin/")


def test_one_central_account_cannot_be_linked_to_two_users(web, central, auth_service):
    _login(web, central)                                  # creates "ada", linked to user-abc
    web.cookies.clear()
    assert web.post("/api/auth/login", json={"username": TEST_USER, "password": TEST_PASSWORD}).status_code == 200
    refused = _login(web, central, link=1)
    assert refused.headers["location"].endswith("sso_error=account")


# ── settings ─────────────────────────────────────────────────────────────────

def test_sso_is_off_unless_all_four_settings_exist(tmp_path):
    full = {"SSO_ISSUER": ISSUER + "/", "SSO_CLIENT_ID": "a", "SSO_CLIENT_SECRET": "b", "SSO_REDIRECT_URI": REDIRECT}
    assert load_sso_settings(tmp_path, full).issuer == ISSUER
    assert load_sso_settings(tmp_path, {k: v for k, v in full.items() if k != "SSO_CLIENT_SECRET"}) is None
    assert load_sso_settings(tmp_path, {}) is None


def test_the_start_route_can_name_github_or_google_and_nothing_else(web, central):
    for name in ("github", "google"):
        assert parse_qs(urlparse(_start(web, central, provider=name)).query)["provider"] == [name]
    for other in ("facebook", "../x", ""):
        assert "provider" not in parse_qs(urlparse(_start(web, central, provider=other)).query)
    assert "provider" not in parse_qs(urlparse(_start(web, central)).query)


def test_the_prompt_can_be_login_and_unknown_values_use_the_default(web, central):
    assert parse_qs(urlparse(_start(web, central, prompt="login")).query)["prompt"] == ["login"]
    for odd in ("none", "x y", "consent"):                  # unknown values fall back to the default
        assert parse_qs(urlparse(_start(web, central, prompt=odd)).query)["prompt"] == ["select_account"]


def test_a_provider_button_goes_straight_there_even_when_signed_in_centrally(web, central):
    """Google/GitHub buttons ask the central server to drop its own sign-in (prompt=login), so there is
    no "continue as" page and no central login page: the person lands on the provider's account picker."""
    google = parse_qs(urlparse(_start(web, central, provider="google")).query)
    assert google["provider"] == ["google"] and google["prompt"] == ["login"]
    assert parse_qs(urlparse(_start(web, central)).query)["prompt"] == ["select_account"]
    explicit = parse_qs(urlparse(_start(web, central, provider="github", prompt="select_account")).query)
    assert explicit["prompt"] == ["select_account"], "an explicit choice is respected"


def test_a_finished_sign_in_is_a_page_not_a_redirect(web, central):
    """The Strict session cookie would be withheld from the request after a redirect that followed a cross-site
    chain. The cookies are set on a 200 page that navigates by itself instead."""
    done = _login(web, central)
    assert done.status_code == 200 and "location" not in done.headers
    assert 'http-equiv="refresh"' in done.text
    assert "qf_session" in done.headers.get("set-cookie", "") or web.cookies.get("qf_session")
