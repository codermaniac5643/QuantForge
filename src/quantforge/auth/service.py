# src/quantforge/auth/service.py
"""
Sign-in for the local web page.

    password  -> Argon2id hash (argon2-cffi defaults); rehashed on sign-in when the defaults change
    sign-in   -> a session row + a JWT (HS256) naming it: sub = username, jti = session id,
                 csrf = a random value the page must echo on every change it makes
    each call -> the JWT is checked (signature, expiry, issuer, audience), THEN its session row
                 (exists, not revoked, not expired, user not disabled). Sign-out revokes the row,
                 so a copied token stops working at once.
    lockout   -> after `max_failed_attempts` wrong passwords in a row, the user is locked for
                 `lock_minutes`; while locked, the password is not even checked.
    sign-up   -> only when `allow_signup` is on: the same username and password rules as the
                 command line, at most `signups_per_hour` new accounts an hour, then signed in.

The signing secret is a random file (mode 600, git-ignored), made on first use. Deleting it
signs everyone out. Every sign-in, failure, lock, sign-out and user change is written to the
append-only web_auth_events table.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from quantforge.database.models.auth import WebAuthEventRecord, WebIdentityRecord, WebSessionRecord, WebUserRecord

ALGORITHM = "HS256"
WEB_SIGNUP = "web sign-up"
SSO_SIGNUP = "single sign-on sign-up"
USERNAME_CHARS = set("abcdefghijklmnopqrstuvwxyz0123456789._-")
EMAIL_SHAPE = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s.]{2,}$")


class AuthSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_hours: float = Field(gt=0, le=24 * 30)
    max_failed_attempts: int = Field(ge=1)
    lock_minutes: float = Field(gt=0)
    min_password_length: int = Field(ge=8)
    secret_file: str
    issuer: str
    audience: str
    session_cookie: str
    csrf_cookie: str
    allowed_hosts: list[str]
    allow_signup: bool = False
    signups_per_hour: int = Field(default=20, ge=1)


def load_auth_settings(config_dir: Path) -> AuthSettings:
    return AuthSettings.model_validate(json.loads((config_dir / "auth.json").read_text(encoding="utf-8")))


class AuthError(Exception):
    """A sign-in or token problem. `status` is the HTTP status the web layer should answer with."""

    def __init__(self, message: str, status: int = 401) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Principal:
    username: str
    session_id: uuid.UUID
    csrf: str
    expires_at: datetime


@dataclass(frozen=True)
class SignIn:
    token: str
    csrf: str
    expires_at: datetime
    username: str


def load_or_create_secret(path: Path) -> bytes:
    """The JWT signing key: 64 random bytes in a file only this user can read."""
    if path.is_file():
        if path.stat().st_mode & 0o077:
            raise AuthError(f"{path} can be read by other users: run chmod 600 on it", 500)
        data = path.read_bytes().strip()
        if len(data) < 64:
            raise AuthError(f"{path} is too short to be a signing key", 500)
        return data
    path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    key = secrets.token_hex(64).encode("ascii")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(key)
    return key


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime | None) -> datetime | None:
    return value if value is None or value.tzinfo else value.replace(tzinfo=timezone.utc)


class AuthService:
    """All sign-in rules. `sessions` opens a database session; each method commits its own work."""

    def __init__(self, settings: AuthSettings, secret: bytes, sessions: Callable[[], Session],
                 clock: Callable[[], datetime] = _now) -> None:
        self.settings = settings
        self._secret = secret
        self._sessions = sessions
        self._clock = clock
        self._hasher = PasswordHasher()
        self._dummy_hash = self._hasher.hash(secrets.token_hex(16))   # same work for unknown users

    # ── users (command line; sign_up is the web route) ──────────────────────────────────────────────────────────────────

    def check_username(self, username: str) -> str:
        name = username.strip().lower()
        if not 3 <= len(name) <= 64 or not set(name) <= USERNAME_CHARS:
            raise AuthError("a username is 3-64 characters: letters, digits, '.', '_' or '-'", 400)
        return name

    def check_email(self, email: str | None) -> str | None:
        """The address in lower case, or None when none was given (an email is optional)."""
        if email is None or not str(email).strip():
            return None
        found = str(email).strip().lower()
        if len(found) > 254 or not EMAIL_SHAPE.match(found):
            raise AuthError("that does not look like an email address", 400)
        return found

    def check_password(self, password: str, username: str) -> None:
        if len(password) < self.settings.min_password_length:
            raise AuthError(f"the password must be at least {self.settings.min_password_length} characters", 400)
        if len(password) > 1024:
            raise AuthError("the password is too long", 400)
        if password.strip().lower() == username.lower():
            raise AuthError("the password must not be the username", 400)

    def add_user(self, username: str, password: str, detail: str | None = None, email: str | None = None,
                 admin: bool = False) -> None:
        name = self.check_username(username)
        self.check_password(password, name)
        address = self.check_email(email)
        with self._sessions() as db:
            if db.scalar(select(WebUserRecord).where(WebUserRecord.username == name)):
                raise AuthError(f"user {name} already exists", 409)
            if address and db.scalar(select(WebUserRecord).where(func.lower(WebUserRecord.email) == address)):
                raise AuthError("an account with that email already exists", 409)
            now = self._clock()
            db.add(WebUserRecord(username=name, password_hash=self._hasher.hash(password), email=address, is_admin=admin,
                                 created_at=now, password_changed_at=now))
            self._event(db, name, "user_added", detail)
            db.commit()

    def is_admin(self, username: str) -> bool:
        with self._sessions() as db:
            return bool(db.scalar(select(WebUserRecord.is_admin).where(WebUserRecord.username == username)))

    def set_admin(self, username: str, admin: bool, by: str = "terminal") -> None:
        """Make or unmake an admin. The last admin cannot be removed: nobody could manage plans afterwards."""
        with self._sessions() as db:
            user = self._user(db, self.check_username(username))
            if not admin and user.is_admin and not db.scalar(
                    select(func.count()).select_from(WebUserRecord).where(
                        WebUserRecord.is_admin.is_(True), WebUserRecord.id != user.id)):
                raise AuthError("this is the only admin: make someone else an admin first", 409)
            user.is_admin = admin
            self._event(db, user.username, "admin_granted" if admin else "admin_removed", f"by {by}")
            db.commit()

    def email_of(self, username: str) -> str | None:
        with self._sessions() as db:
            return db.scalar(select(WebUserRecord.email).where(WebUserRecord.username == username))

    def sign_up(self, username: str, password: str, user_agent: str | None = None, email: str | None = None) -> SignIn:
        """A new account made from the web page, then signed in. Refused when sign-up is off
        or when `signups_per_hour` accounts were already made from the web in the last hour."""
        if not self.settings.allow_signup:
            raise AuthError("sign-up is turned off: ask the owner to add you", 403)
        if self.check_email(email) is None:
            raise AuthError("an email address is needed to create an account", 400)
        since = self._clock() - timedelta(hours=1)
        with self._sessions() as db:
            recent = db.scalar(select(func.count()).select_from(WebAuthEventRecord).where(
                WebAuthEventRecord.event == "user_added", WebAuthEventRecord.detail == WEB_SIGNUP,
                WebAuthEventRecord.at > since))
        if (recent or 0) >= self.settings.signups_per_hour:
            raise AuthError("too many new accounts in the last hour: try again later", 429)
        self.add_user(username, password, detail=WEB_SIGNUP, email=email)
        return self.sign_in(username, password, user_agent)

    def set_password(self, username: str, password: str) -> int:
        """New password; every open session of the user is ended. Returns how many were ended."""
        name = self.check_username(username)
        self.check_password(password, name)
        with self._sessions() as db:
            user = self._user(db, name)
            user.password_hash = self._hasher.hash(password)
            user.password_changed_at = self._clock()
            user.failed_attempts, user.locked_until = 0, None
            ended = self._revoke_all(db, user)
            self._event(db, name, "password_changed", f"{ended} sessions ended")
            db.commit()
            return ended

    def set_disabled(self, username: str, disabled: bool) -> None:
        with self._sessions() as db:
            user = self._user(db, self.check_username(username))
            user.disabled = disabled
            ended = self._revoke_all(db, user) if disabled else 0
            self._event(db, user.username, "user_disabled" if disabled else "user_enabled",
                        f"{ended} sessions ended" if disabled else None)
            db.commit()

    def unlock(self, username: str) -> None:
        with self._sessions() as db:
            user = self._user(db, self.check_username(username))
            user.failed_attempts, user.locked_until = 0, None
            self._event(db, user.username, "unlocked")
            db.commit()

    def end_sessions(self, username: str) -> int:
        with self._sessions() as db:
            user = self._user(db, self.check_username(username))
            ended = self._revoke_all(db, user)
            self._event(db, user.username, "sessions_ended", f"{ended} sessions ended")
            db.commit()
            return ended

    def users(self) -> list[dict]:
        now = self._clock()
        with self._sessions() as db:
            rows = db.scalars(select(WebUserRecord).order_by(WebUserRecord.username)).all()
            out = []
            for u in rows:
                live = db.scalars(select(WebSessionRecord).where(
                    WebSessionRecord.user_id == u.id, WebSessionRecord.revoked_at.is_(None),
                    WebSessionRecord.expires_at > now)).all()
                locked = _aware(u.locked_until)
                out.append({"username": u.username, "email": u.email, "is_admin": u.is_admin, "created_at": u.created_at,
                            "disabled": u.disabled,
                            "locked_until": locked if locked and locked > now else None,
                            "last_login_at": _aware(u.last_login_at), "open_sessions": len(live)})
            return out

    def events(self, limit: int = 50) -> list[WebAuthEventRecord]:
        with self._sessions() as db:
            rows = db.scalars(select(WebAuthEventRecord).order_by(WebAuthEventRecord.id.desc()).limit(limit)).all()
            db.expunge_all()
            return list(rows)

    # ── sign-in, checks, sign-out (web) ──────────────────────────────────────

    def sign_in(self, username: str, password: str, user_agent: str | None = None) -> SignIn:
        name = username.strip().lower()[:254]
        now = self._clock()
        with self._sessions() as db:
            # Either the username or the email address signs in; a username can never contain "@".
            by = func.lower(WebUserRecord.email) if "@" in name else WebUserRecord.username
            user = db.scalar(select(WebUserRecord).where(by == name)) if name else None
            if user is not None:
                name = user.username
            if user is None:
                self._verify(self._dummy_hash, password)
                self._event(db, name or "-", "login_failed", "unknown user")
                db.commit()
                raise AuthError("wrong username or password")
            locked = _aware(user.locked_until)
            if locked and locked > now:
                self._event(db, name, "login_refused", "locked")
                db.commit()
                raise AuthError(f"too many wrong passwords: try again after {locked.astimezone():%H:%M}", 429)
            if user.disabled:
                self._verify(self._dummy_hash, password)
                self._event(db, name, "login_refused", "disabled")
                db.commit()
                raise AuthError("wrong username or password")
            if not self._verify(user.password_hash, password):
                user.failed_attempts += 1
                if user.failed_attempts >= self.settings.max_failed_attempts:
                    user.locked_until = now + timedelta(minutes=self.settings.lock_minutes)
                    user.failed_attempts = 0
                    self._event(db, name, "locked", f"{self.settings.max_failed_attempts} wrong passwords")
                else:
                    self._event(db, name, "login_failed", f"attempt {user.failed_attempts}")
                db.commit()
                raise AuthError("wrong username or password")
            if self._hasher.check_needs_rehash(user.password_hash):
                user.password_hash = self._hasher.hash(password)
            user.failed_attempts, user.locked_until, user.last_login_at = 0, None, now
            return self._open_session(db, user, now, user_agent)

    def check(self, token: str) -> Principal:
        """The signed-in user behind a token, or AuthError(401)."""
        try:
            claims = jwt.decode(token, self._secret, algorithms=[ALGORITHM], audience=self.settings.audience,
                                issuer=self.settings.issuer,
                                options={"require": ["sub", "jti", "csrf", "iat", "exp", "iss", "aud"]})
            session_id = uuid.UUID(str(claims["jti"]))
        except (jwt.PyJWTError, ValueError):
            raise AuthError("not signed in") from None
        now = self._clock()
        with self._sessions() as db:
            row = db.get(WebSessionRecord, session_id)
            if row is None or row.revoked_at is not None or _aware(row.expires_at) <= now:
                raise AuthError("the session has ended: sign in again")
            user = db.get(WebUserRecord, row.user_id)
            if user is None or user.disabled or user.username != claims["sub"]:
                raise AuthError("the session has ended: sign in again")
            return Principal(username=user.username, session_id=session_id, csrf=str(claims["csrf"]),
                             expires_at=_aware(row.expires_at))

    def sign_out(self, principal: Principal) -> None:
        with self._sessions() as db:
            db.execute(update(WebSessionRecord).where(WebSessionRecord.id == principal.session_id,
                                                      WebSessionRecord.revoked_at.is_(None))
                       .values(revoked_at=self._clock()))
            self._event(db, principal.username, "logout")
            db.commit()

    # ── single sign-on (the central OAuth/OIDC server) ───────────────────────

    def sign_in_sso(self, issuer: str, subject: str, email: str | None, user_agent: str | None = None) -> SignIn:
        """Sign in the person the central server vouched for.

        The identity is (issuer, subject). A first visit makes a new local account with a password that
        nobody knows (so the only way in is the central server). It is NEVER matched to an existing
        account by email: local emails are not verified, so that would let someone who registered here
        first with your address take over your sign-in. Linking an existing account is done from inside
        that account (`link_sso`).
        """
        now = self._clock()
        with self._sessions() as db:
            found = db.scalar(select(WebIdentityRecord).where(
                WebIdentityRecord.issuer == issuer, WebIdentityRecord.subject == subject))
            if found is not None:
                user = db.get(WebUserRecord, found.user_id)
                if user.disabled:
                    self._event(db, user.username, "login_refused", "disabled (single sign-on)")
                    db.commit()
                    raise AuthError("this account is disabled", 403)
            else:
                user = self._new_sso_user(db, issuer, subject, email, now)
            user.last_login_at = now
            self._event(db, user.username, "sso_login")
            return self._open_session(db, user, now, user_agent)

    def link_sso(self, username: str, issuer: str, subject: str, email: str | None) -> None:
        """Attach a central-server identity to an existing local user (who is signed in)."""
        with self._sessions() as db:
            user = self._user(db, self.check_username(username))
            taken = db.scalar(select(WebIdentityRecord).where(
                WebIdentityRecord.issuer == issuer, WebIdentityRecord.subject == subject))
            if taken is not None:
                if taken.user_id == user.id:
                    return
                raise AuthError("that single sign-on account is already linked to another user", 409)
            db.add(WebIdentityRecord(user_id=user.id, issuer=issuer, subject=subject,
                                     email=(email or None) and email[:254], created_at=self._clock()))
            self._event(db, user.username, "sso_linked")
            db.commit()

    def sso_linked(self, username: str, issuer: str) -> bool:
        with self._sessions() as db:
            user = self._user(db, username)
            return db.scalar(select(func.count()).select_from(WebIdentityRecord).where(
                WebIdentityRecord.user_id == user.id, WebIdentityRecord.issuer == issuer)) > 0

    def _new_sso_user(self, db: Session, issuer: str, subject: str, email: str | None, now: datetime) -> WebUserRecord:
        if not self.settings.allow_signup:
            raise AuthError("sign-up is turned off: ask the owner to add you", 403)
        address = self.check_email(email)
        if address is None:
            raise AuthError("the sign-in server did not share an email address", 400)
        recent = db.scalar(select(func.count()).select_from(WebAuthEventRecord).where(
            WebAuthEventRecord.event == "user_added", WebAuthEventRecord.detail.in_([WEB_SIGNUP, SSO_SIGNUP]),
            WebAuthEventRecord.at > now - timedelta(hours=1)))
        if (recent or 0) >= self.settings.signups_per_hour:
            raise AuthError("too many new accounts in the last hour: try again later", 429)
        if db.scalar(select(WebUserRecord).where(func.lower(WebUserRecord.email) == address)):
            raise AuthError("an account with that email already exists here: sign in with its password, then "
                            "link single sign-on from your account", 409)
        username = self._free_username(db, address)
        user = WebUserRecord(username=username, password_hash=self._hasher.hash(secrets.token_urlsafe(48)),
                             email=address, created_at=now, password_changed_at=now)
        db.add(user)
        db.flush()
        db.add(WebIdentityRecord(user_id=user.id, issuer=issuer, subject=subject, email=address, created_at=now))
        self._event(db, username, "user_added", SSO_SIGNUP)
        return user

    def _free_username(self, db: Session, email: str) -> str:
        base = "".join(c for c in email.split("@")[0].lower() if c in USERNAME_CHARS)[:56] or "user"
        base = base.ljust(3, "0")
        for attempt in range(50):
            candidate = base if attempt == 0 else f"{base}{secrets.randbelow(10_000):04d}"
            if db.scalar(select(WebUserRecord).where(WebUserRecord.username == candidate)) is None:
                return candidate
        raise AuthError("could not choose a username: try again", 500)

    def _open_session(self, db: Session, user: WebUserRecord, now: datetime, user_agent: str | None) -> SignIn:
        """Shared by password and single sign-on: one session row, its JWT, the CSRF value. Commits."""
        expires = now + timedelta(hours=self.settings.session_hours)
        row = WebSessionRecord(id=uuid.uuid4(), user_id=user.id, issued_at=now, expires_at=expires,
                               user_agent=(user_agent or "")[:200] or None)
        db.add(row)
        csrf = secrets.token_urlsafe(32)
        token = jwt.encode({"sub": user.username, "jti": str(row.id), "csrf": csrf, "iat": now, "nbf": now,
                            "exp": expires, "iss": self.settings.issuer, "aud": self.settings.audience},
                           self._secret, algorithm=ALGORITHM)
        self._event(db, user.username, "login_ok")
        db.commit()
        return SignIn(token=token, csrf=csrf, expires_at=expires, username=user.username)

    # ── helpers ──────────────────────────────────────────────────────────────

    def _verify(self, hashed: str, password: str) -> bool:
        try:
            return self._hasher.verify(hashed, password[:1024])
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            return False

    @staticmethod
    def _user(db: Session, name: str) -> WebUserRecord:
        user = db.scalar(select(WebUserRecord).where(WebUserRecord.username == name))
        if user is None:
            raise AuthError(f"no user {name}", 404)
        return user

    def _revoke_all(self, db: Session, user: WebUserRecord) -> int:
        result = db.execute(update(WebSessionRecord).where(WebSessionRecord.user_id == user.id,
                                                           WebSessionRecord.revoked_at.is_(None))
                            .values(revoked_at=self._clock()))
        return int(result.rowcount or 0)

    def _event(self, db: Session, username: str, event: str, detail: str | None = None) -> None:
        db.add(WebAuthEventRecord(at=self._clock(), username=username[:64], event=event, detail=detail))


def build_service(root: Path, sessions: Callable[[], Session] | None = None) -> AuthService:
    """The service for this checkout: config/auth.json, the secret file, the real database."""
    settings = load_auth_settings(root / "config")
    secret_path = Path(settings.secret_file)
    secret = load_or_create_secret(secret_path if secret_path.is_absolute() else root / secret_path)
    if sessions is None:
        import logging

        from quantforge.database.connection import SessionLocal, engine

        # The engine echoes SQL in development. Sign-in statements carry password hashes and
        # session ids, which must never reach a log; it would also flood `serve` on every request.
        engine.echo = False
        logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)
        sessions = SessionLocal
    return AuthService(settings, secret, sessions)
