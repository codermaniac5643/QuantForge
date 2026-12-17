"""Web sign-in: passwords, JWT sessions, lockout, sign-out, CSRF, host check and the CLI."""

from __future__ import annotations

import os
import re
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
import pytest
from click.testing import CliRunner
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from quantforge.auth import service as auth_module
from quantforge.auth.service import AuthError, AuthService, load_or_create_secret
from quantforge.database.models.auth import WebAuthEventRecord, WebUserRecord
from quantforge.web.auth import _safe_next
from quantforge.web.server import create_app
from tests.conftest import TEST_PASSWORD, TEST_USER, sign_in

ROOT = Path(__file__).resolve().parents[2]


class Clock:
    def __init__(self) -> None:
        # Starts at the real time: PyJWT checks expiry against the real clock, so a fixed
        # date here makes every token look expired once that date is 12 hours past.
        self.now = datetime.now(timezone.utc).replace(microsecond=0)

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def clocked(auth_service):
    """The same service with a clock the test can move."""
    clock = Clock()
    service = AuthService(auth_service.settings, auth_service._secret, auth_service._sessions, clock=clock)
    return service, clock


def _events(service) -> list[str]:
    return [e.event for e in reversed(service.events(100))]


# ── Users ────────────────────────────────────────────────────────────────────

def test_passwords_are_stored_only_as_argon2_hashes(auth_service, session_factory):
    with session_factory() as db:
        user = db.scalar(select(WebUserRecord).where(WebUserRecord.username == TEST_USER))
    assert user.password_hash.startswith("$argon2id$") and TEST_PASSWORD not in user.password_hash


@pytest.mark.parametrize("name, password, message", [
    ("ab", "long enough password", "3-64 characters"),
    ("bad name!", "long enough password", "3-64 characters"),
    ("newuser", "short", "at least 12"),
    ("longusername1", "longusername1", "must not be the username"),
    (TEST_USER, "another long password", "already exists"),
])
def test_bad_users_are_refused(auth_service, name, password, message):
    with pytest.raises(AuthError, match=message):
        auth_service.add_user(name, password)


def test_usernames_are_case_insensitive(auth_service):
    assert auth_service.sign_in("  TESTER ", TEST_PASSWORD).username == TEST_USER


# ── Sign-in and tokens ───────────────────────────────────────────────────────

def test_sign_in_gives_a_token_naming_a_session(auth_service):
    done = auth_service.sign_in(TEST_USER, TEST_PASSWORD, "pytest")
    claims = jwt.decode(done.token, auth_service._secret, algorithms=["HS256"], audience="quantforge-web")
    assert claims["sub"] == TEST_USER and claims["csrf"] == done.csrf and claims["iss"] == "quantforge"
    assert claims["exp"] - claims["iat"] == 12 * 3600
    who = auth_service.check(done.token)
    assert who.username == TEST_USER and str(who.session_id) == claims["jti"]


def test_wrong_password_and_unknown_user_look_the_same(auth_service):
    for name, password in ((TEST_USER, "wrong password!"), ("nobody", TEST_PASSWORD), ("", "")):
        with pytest.raises(AuthError, match="^wrong username or password$") as caught:
            auth_service.sign_in(name, password)
        assert caught.value.status == 401
    assert _events(auth_service)[-3:] == ["login_failed"] * 3


def test_five_wrong_passwords_lock_for_fifteen_minutes(clocked):
    service, clock = clocked
    for _ in range(4):
        with pytest.raises(AuthError, match="wrong username"):
            service.sign_in(TEST_USER, "wrong password!")
    service.sign_in(TEST_USER, TEST_PASSWORD)                        # success resets the count
    for _ in range(5):
        with pytest.raises(AuthError, match="wrong username"):
            service.sign_in(TEST_USER, "wrong password!")
    with pytest.raises(AuthError, match="too many wrong passwords") as caught:
        service.sign_in(TEST_USER, TEST_PASSWORD)                    # right password, still locked
    assert caught.value.status == 429
    assert service.users()[0]["locked_until"] == clock.now + timedelta(minutes=15)
    clock.now += timedelta(minutes=15, seconds=1)
    assert service.sign_in(TEST_USER, TEST_PASSWORD).username == TEST_USER
    assert "locked" in _events(service) and "login_refused" in _events(service)


def test_unlock_lifts_a_lock(clocked):
    service, _ = clocked
    for _ in range(5):
        with pytest.raises(AuthError):
            service.sign_in(TEST_USER, "wrong password!")
    service.unlock(TEST_USER)
    assert service.sign_in(TEST_USER, TEST_PASSWORD)


def test_a_session_ends_at_sign_out_expiry_password_change_and_disable(clocked):
    service, clock = clocked
    out = service.sign_in(TEST_USER, TEST_PASSWORD)
    service.sign_out(service.check(out.token))
    with pytest.raises(AuthError, match="session has ended"):
        service.check(out.token)

    late = service.sign_in(TEST_USER, TEST_PASSWORD)
    clock.now += timedelta(hours=12, seconds=1)
    with pytest.raises(AuthError):
        service.check(late.token)

    changed = service.sign_in(TEST_USER, TEST_PASSWORD)
    assert service.set_password(TEST_USER, "a brand new password") >= 1
    with pytest.raises(AuthError):
        service.check(changed.token)
    with pytest.raises(AuthError):
        service.sign_in(TEST_USER, TEST_PASSWORD)

    disabled = service.sign_in(TEST_USER, "a brand new password")
    service.set_disabled(TEST_USER, True)
    with pytest.raises(AuthError):
        service.check(disabled.token)
    with pytest.raises(AuthError, match="wrong username or password"):
        service.sign_in(TEST_USER, "a brand new password")
    service.set_disabled(TEST_USER, False)
    assert service.sign_in(TEST_USER, "a brand new password")


def test_forged_and_tampered_tokens_are_refused(auth_service):
    good = auth_service.sign_in(TEST_USER, TEST_PASSWORD)
    claims = jwt.decode(good.token, auth_service._secret, algorithms=["HS256"], audience="quantforge-web")
    forged = [
        jwt.encode(claims, b"another secret that is long enough to sign with" * 2, algorithm="HS256"),
        jwt.encode({**claims, "sub": "admin"}, b"x" * 64, algorithm="HS256"),
        jwt.encode(claims, None, algorithm="none"),
        jwt.encode({**claims, "aud": "elsewhere"}, auth_service._secret, algorithm="HS256"),
        jwt.encode({k: v for k, v in claims.items() if k != "csrf"}, auth_service._secret, algorithm="HS256"),
        jwt.encode({**claims, "jti": str(uuid.uuid4())}, auth_service._secret, algorithm="HS256"),
        jwt.encode({**claims, "sub": "someone"}, auth_service._secret, algorithm="HS256"),
        good.token[:-2] + ("AA" if not good.token.endswith("AA") else "BB"),
        "not a token",
    ]
    for token in forged:
        with pytest.raises(AuthError):
            auth_service.check(token)


def test_the_event_log_is_append_only(auth_service, session_factory):
    with session_factory() as db:
        db.execute(text("""
            CREATE OR REPLACE FUNCTION web_auth_events_no_change() RETURNS trigger AS $$
            BEGIN RAISE EXCEPTION 'web_auth_events is append-only'; END; $$ LANGUAGE plpgsql;
            DROP TRIGGER IF EXISTS web_auth_events_append_only ON web_auth_events;
            CREATE TRIGGER web_auth_events_append_only BEFORE UPDATE OR DELETE ON web_auth_events
            FOR EACH ROW EXECUTE FUNCTION web_auth_events_no_change();"""))
        assert db.scalar(select(WebAuthEventRecord).limit(1)) is not None
        with pytest.raises(DBAPIError, match="append-only"):
            db.execute(text("DELETE FROM web_auth_events"))


# ── Secret file ──────────────────────────────────────────────────────────────

def test_the_secret_file_is_private_and_checked(tmp_path):
    path = tmp_path / "auth_data" / "jwt_secret.key"
    key = load_or_create_secret(path)
    assert len(key) == 128 and oct(path.stat().st_mode & 0o777) == "0o600"
    assert oct(path.parent.stat().st_mode & 0o777) == "0o700"
    assert load_or_create_secret(path) == key
    os.chmod(path, 0o644)
    with pytest.raises(AuthError, match="chmod 600"):
        load_or_create_secret(path)
    os.chmod(path, 0o600)
    path.write_bytes(b"short")
    with pytest.raises(AuthError, match="too short"):
        load_or_create_secret(path)


# ── Web ──────────────────────────────────────────────────────────────────────

@pytest.fixture
def web(auth_service, tmp_path):
    (tmp_path / "accounts").mkdir()
    app = create_app(ROOT, data_dir=tmp_path, accounts_dir=tmp_path / "accounts", auth=auth_service,
                     extra_hosts={"testserver"})
    return TestClient(app)


def test_everything_but_the_sign_in_page_needs_a_session(web):
    assert web.get("/api/charts/version").status_code == 401
    assert web.get("/api/auth/me").status_code == 401
    page = web.get("/charts/?symbol=TCS", follow_redirects=False)
    assert page.status_code == 303 and page.headers["location"] == "/signin/?next=/charts/?symbol=TCS"
    assert web.get("/charts/app.js", follow_redirects=False).status_code == 303
    signin = web.get("/signin/")
    assert signin.status_code == 200 and "Sign in" in signin.text
    assert "script-src 'self'" in signin.headers["content-security-policy"]
    assert signin.headers["x-frame-options"] == "DENY" and signin.headers["cache-control"] == "no-store"
    assert web.put("/api/charts/watchlists", json={}).status_code == 401


def test_requests_for_another_host_are_refused(web):
    assert web.get("/signin/", headers={"host": "evil.example"}).status_code == 400
    assert web.get("/signin/", headers={"host": "localhost:8765"}).status_code == 200


def test_sign_in_sets_strict_http_only_cookies(web):
    response = web.post("/api/auth/login", json={"username": TEST_USER, "password": TEST_PASSWORD})
    assert response.status_code == 200 and response.json()["username"] == TEST_USER
    cookies = response.headers.get_list("set-cookie")
    session = next(c for c in cookies if c.startswith("qf_session="))
    csrf = next(c for c in cookies if c.startswith("qf_csrf="))
    assert "HttpOnly" in session and "SameSite=strict" in session and "Max-Age=43200" in session
    assert "HttpOnly" not in csrf and "SameSite=strict" in csrf
    assert web.get("/api/auth/me").json()["username"] == TEST_USER
    assert web.get("/charts/").status_code == 200


@pytest.fixture
def open_web(auth_service, tmp_path):
    """The web app with sign-up turned on, at most 2 new accounts an hour."""
    settings = auth_service.settings.model_copy(update={"allow_signup": True, "signups_per_hour": 2})
    service = AuthService(settings, auth_service._secret, auth_service._sessions)
    (tmp_path / "accounts").mkdir()
    app = create_app(ROOT, data_dir=tmp_path, accounts_dir=tmp_path / "accounts", auth=service,
                     extra_hosts={"testserver"})
    return TestClient(app), service


def test_sign_up_is_off_unless_the_config_turns_it_on(web):
    assert web.get("/api/auth/options").json() == {"signup": False, "min_password_length": 12, "sso": False}
    refused = web.post("/api/auth/signup", json={"username": "newcomer", "password": "a long password 1"})
    assert refused.status_code == 403 and "turned off" in refused.json()["detail"]
    assert web.get("/api/auth/me").status_code == 401


def test_sign_up_makes_the_account_and_signs_it_in(open_web):
    web, service = open_web
    assert web.get("/api/auth/options").json()["signup"] is True
    made = web.post("/api/auth/signup", json={"username": " NewComer ", "password": "a long password 1", "email": "x@example.com"})
    assert made.status_code == 200 and made.json()["username"] == "newcomer"
    session = next(c for c in made.headers.get_list("set-cookie") if c.startswith("qf_session="))
    assert "HttpOnly" in session and "SameSite=strict" in session
    assert web.get("/api/auth/me").json()["username"] == "newcomer"
    added = [e for e in service.events(10) if e.event == "user_added"]
    assert added[0].username == "newcomer" and added[0].detail == "web sign-up"


def test_sign_up_keeps_the_command_line_rules(open_web):
    web, _ = open_web
    taken = web.post("/api/auth/signup", json={"username": TEST_USER, "password": "a long password 1", "email": "x@example.com"})
    assert taken.status_code == 409
    short = web.post("/api/auth/signup", json={"username": "newcomer", "password": "short", "email": "x@example.com"})
    assert short.status_code == 400 and "at least 12" in short.json()["detail"]
    same = web.post("/api/auth/signup", json={"username": "longusername1", "password": "longusername1", "email": "x@example.com"})
    assert same.status_code == 400
    assert web.post("/api/auth/signup", data={"username": "a", "password": "b"}).status_code == 415
    foreign = web.post("/api/auth/signup", json={"username": "newcomer", "password": "a long password 1", "email": "x@example.com"},
                       headers={"origin": "https://evil.example"})
    assert foreign.status_code == 403


def test_sign_up_is_capped_each_hour(open_web):
    web, _ = open_web
    for name in ("first.one", "second.one"):
        assert web.post("/api/auth/signup", json={"username": name, "password": "a long password 1",
                                                  "email": f"{name}@example.com"}).status_code == 200
    capped = web.post("/api/auth/signup", json={"username": "third.one", "password": "a long password 1",
                                                "email": "third.one@example.com"})
    assert capped.status_code == 429


def test_the_sign_in_page_loads_its_own_script_fonts_and_no_inline_script(web):
    page = web.get("/signin/").text
    assert '<script src="signin.js"></script>' in page and "<script>" not in page
    assert web.get("/signin/signin.js").status_code == 200
    assert web.get("/signin/fonts.css").status_code == 200 and web.get("/signin/fonts/1.woff2").status_code == 200


def test_the_landing_page_needs_a_session_and_loads_no_inline_script(web):
    out = web.get("/", follow_redirects=False)
    assert out.status_code == 303 and out.headers["location"] == "/welcome/"
    assert web.get("/home/home.js", follow_redirects=False).status_code == 303
    sign_in(web)
    page = web.get("/").text
    assert '<script src="/home/home.js"></script>' in page and "<script>" not in page
    assert web.get("/home/home.js").status_code == 200 and web.get("/home/home.css").status_code == 200


def test_the_app_needs_a_session_and_loads_only_its_own_scripts(web):
    out = web.get("/app/", follow_redirects=False)
    assert out.status_code == 303 and out.headers["location"].startswith("/signin/")
    assert web.get("/app/core.js", follow_redirects=False).status_code == 303
    sign_in(web)
    page = web.get("/app/")
    assert page.status_code == 200 and "<script>" not in page.text
    scripts = re.findall(r'<script src="([^"]+)"></script>', page.text)
    assert "/app/nav.js" in scripts and "/app/core.js" in scripts and scripts[-1] == "/app/main.js"
    for path in scripts + ["/app/app.css", "/app/nav.css", "/signin/fonts.css"]:
        assert web.get(path).status_code == 200, path
    assert "script-src 'self'" in page.headers["content-security-policy"]


def test_the_welcome_page_is_public_and_loads_no_inline_script(web):
    page = web.get("/welcome/")
    assert page.status_code == 200 and "From a paper to a paper trade" in page.text
    assert '<script src="/welcome/welcome.js"></script>' in page.text and "<script>" not in page.text
    assert web.get("/welcome/welcome.js").status_code == 200 and web.get("/welcome/welcome.css").status_code == 200
    assert "script-src 'self'" in page.headers["content-security-policy"]
    assert web.get("/home/home.js", follow_redirects=False).status_code == 303   # the signed-in page stays private


def test_bad_sign_in_requests(web):
    wrong = web.post("/api/auth/login", json={"username": TEST_USER, "password": "nope nope nope"})
    assert wrong.status_code == 401 and "qf_session" not in wrong.headers.get("set-cookie", "")
    assert web.post("/api/auth/login", data={"username": TEST_USER, "password": TEST_PASSWORD}).status_code == 415
    assert web.post("/api/auth/login", content=b"{}", headers={"content-type": "application/json"}).status_code == 400
    foreign = web.post("/api/auth/login", json={"username": TEST_USER, "password": TEST_PASSWORD},
                       headers={"origin": "https://evil.example"})
    assert foreign.status_code == 403


def test_changes_need_the_csrf_token(web):
    sign_in(web)
    token = web.headers.pop("X-CSRF-Token")
    assert web.put("/api/charts/watchlists", json={"lists": {"a": []}}).status_code == 403
    assert web.put("/api/charts/watchlists", json={"lists": {"a": []}},
                   headers={"X-CSRF-Token": "guess"}).status_code == 403
    assert web.put("/api/charts/watchlists", json={"lists": {"a": []}},
                   headers={"X-CSRF-Token": token}).status_code == 200


def test_bearer_tokens_work_without_cookies_or_csrf(web, auth_service):
    token = auth_service.sign_in(TEST_USER, TEST_PASSWORD).token
    bearer = {"authorization": f"Bearer {token}"}
    assert web.get("/api/auth/me", headers=bearer).json()["username"] == TEST_USER
    assert web.put("/api/charts/watchlists", json={"lists": {"a": []}}, headers=bearer).status_code == 200
    assert web.get("/api/auth/me", headers={"authorization": "Bearer junk"}).status_code == 401


def test_sign_out_ends_the_session_and_clears_cookies(web):
    sign_in(web)
    out = web.post("/api/auth/logout")
    assert out.status_code == 200
    assert all("Max-Age=0" in c or "expires=" in c.lower() for c in out.headers.get_list("set-cookie"))
    web.cookies.clear()
    assert web.get("/api/auth/me").status_code == 401


def test_a_copied_cookie_stops_working_after_sign_out(web):
    sign_in(web)
    stolen = web.cookies.get("qf_session")
    web.post("/api/auth/logout")
    web.cookies.set("qf_session", stolen)            # the copy, put back after sign-out
    assert web.get("/api/auth/me").status_code == 401


@pytest.mark.parametrize("target, expected", [
    ("/charts/?symbol=TCS", "/charts/?symbol=TCS"), ("//evil.example", "/"), ("https://evil.example", "/"),
    ("/\\evil.example", "/"), (None, "/"), ("", "/"),
])
def test_next_only_goes_to_this_server(target, expected):
    assert _safe_next(target) == expected


# ── Command line ─────────────────────────────────────────────────────────────

def test_cli_adds_and_lists_users_with_a_hidden_prompt(auth_service, monkeypatch):
    from quantforge.cli.commands import auth as cli_auth
    from quantforge.cli.main import cli

    monkeypatch.setattr(cli_auth, "build_service", lambda root: auth_service)
    runner = CliRunner()
    added = runner.invoke(cli, ["auth", "add-user", "Second"], input="a long password 1\na long password 1\n")
    assert added.exit_code == 0 and "user second created" in added.output
    assert "a long password 1" not in added.output
    listed = runner.invoke(cli, ["auth", "users"])
    assert "second" in listed.output and TEST_USER in listed.output and "active" in listed.output
    dup = runner.invoke(cli, ["auth", "add-user", "second"], input="a long password 1\na long password 1\n")
    assert dup.exit_code != 0 and "already exists" in dup.output
    assert "user_added" in runner.invoke(cli, ["auth", "events"]).output
    assert runner.invoke(cli, ["auth", "unlock", "nobody"]).exit_code != 0


def test_build_service_reads_the_real_config(tmp_path, monkeypatch):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "auth.json").write_text((ROOT / "config" / "auth.json").read_text())
    service = auth_module.build_service(tmp_path, sessions=lambda: None)
    assert service.settings.session_hours == 12 and service.settings.max_failed_attempts == 5
    assert (tmp_path / "auth_data" / "jwt_secret.key").is_file()


def test_email_is_needed_to_sign_up_checked_unique_and_kept_in_lower_case(auth_service):
    auth_service.settings.allow_signup = True
    for missing in (None, "", "   "):
        with pytest.raises(AuthError) as refused:
            auth_service.sign_up("no.email", "a long enough password", email=missing)
        assert refused.value.status == 400 and "email" in str(refused.value)
    auth_service.sign_up("has.email", "a long enough password", email="  Person@Example.COM ")
    assert auth_service.email_of("has.email") == "person@example.com"
    with pytest.raises(AuthError) as taken:
        auth_service.sign_up("other.name", "a long enough password", email="PERSON@example.com")
    assert taken.value.status == 409
    for bad in ("not-an-email", "a@b", "x" * 300 + "@example.com", "two words@example.com"):
        with pytest.raises(AuthError) as refused:
            auth_service.sign_up("bad.mail", "a long enough password", email=bad)
        assert refused.value.status == 400
    # the terminal can still make an account without one (the owner's first account)
    auth_service.add_user("terminal.made", "a long enough password")
    assert auth_service.email_of("terminal.made") is None


def test_sign_in_works_with_the_username_or_the_email(auth_service):
    auth_service.settings.allow_signup = True
    auth_service.sign_up("both.ways", "a long enough password", email="Both@Example.com")
    assert auth_service.sign_in("both.ways", "a long enough password").username == "both.ways"
    assert auth_service.sign_in(" BOTH@example.COM ", "a long enough password").username == "both.ways"
    with pytest.raises(AuthError, match="wrong username or password"):
        auth_service.sign_in("both@example.com", "wrong password here")
    with pytest.raises(AuthError, match="wrong username or password"):
        auth_service.sign_in("nobody@example.com", "a long enough password")
    # wrong passwords by email count toward the same lock as the username
    for _ in range(auth_service.settings.max_failed_attempts):
        with pytest.raises(AuthError):
            auth_service.sign_in("both@example.com", "wrong password here")
    with pytest.raises(AuthError) as locked:
        auth_service.sign_in("both.ways", "a long enough password")
    assert locked.value.status == 429


def test_the_routes_need_an_email_to_sign_up_and_take_either_to_sign_in(open_web):
    web, service = open_web
    none = web.post("/api/auth/signup", json={"username": "no.mail", "password": "a long password 1"})
    assert none.status_code == 400 and "email" in none.json()["detail"]
    made = web.post("/api/auth/signup", json={"username": "with.mail", "password": "a long password 1",
                                              "email": "Me@Example.com"})
    assert made.status_code == 200
    assert web.get("/api/auth/me").json()["email"] == "me@example.com"
    service.settings.signups_per_hour = 10
    dupe = TestClient(web.app).post("/api/auth/signup", json={"username": "third.one", "password": "a long password 1",
                                                              "email": "me@example.com"})
    assert dupe.status_code == 409
    wrong_type = TestClient(web.app).post("/api/auth/signup", json={"username": "fourth.one",
                                                                    "password": "a long password 1", "email": 12})
    assert wrong_type.status_code == 400
    by_email = TestClient(web.app)
    assert by_email.post("/api/auth/login", json={"email": "ME@example.com", "password": "a long password 1"}).status_code == 200
    assert by_email.get("/api/auth/me").json()["username"] == "with.mail"


def test_admin_role_is_given_taken_and_the_last_admin_stays(auth_service):
    auth_service.add_user("second.admin", "a long enough password", admin=True)
    assert auth_service.is_admin("second.admin") and not auth_service.is_admin(TEST_USER)
    auth_service.set_admin(TEST_USER, True)
    auth_service.set_admin("second.admin", False)
    with pytest.raises(AuthError) as only:
        auth_service.set_admin(TEST_USER, False)
    assert only.value.status == 409 and auth_service.is_admin(TEST_USER)
    assert any(e.event == "admin_granted" for e in auth_service.events(10))
