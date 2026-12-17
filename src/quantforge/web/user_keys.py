# src/quantforge/web/user_keys.py
"""
Each person's own provider keys (OpenAI, OpenRouter), so paid work runs on their account.

- Stored encrypted (Fernet). The encryption key is QUANTFORGE_VAULT_KEY when set, otherwise a file
  in auth_data/ only this user can read. Losing it makes saved keys unreadable; people add them again.
- A key is never sent back: the page sees the last four characters only.
- A job gets the key in its own environment for its one run. It is never put on the command line,
  and the job's saved output has every key value blanked.
"""

from __future__ import annotations

import base64
import hashlib
import os
import uuid
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from quantforge.database.models.auth import UserApiKeyRecord, WebAuthEventRecord

# provider -> (environment variable the commands read, what the page calls it)
PROVIDERS: dict[str, tuple[str, str]] = {
    "openai": ("OPENAI_API_KEY", "OpenAI"),
    "openrouter": ("OPENROUTER_API_KEY", "OpenRouter"),
}


class KeyError_(Exception):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


def _fernet(root: Path) -> Fernet:
    env = os.environ.get("QUANTFORGE_VAULT_KEY", "").strip()
    if env:
        return Fernet(base64.urlsafe_b64encode(hashlib.sha256(env.encode()).digest()))
    path = root / "auth_data" / "vault.key"
    if not path.is_file():
        path.parent.mkdir(parents=True, exist_ok=True)
        os.chmod(path.parent, 0o700)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(Fernet.generate_key())
    elif path.stat().st_mode & 0o077:
        raise KeyError_(f"{path} can be read by other users: run chmod 600 on it", 500)
    return Fernet(path.read_bytes().strip())


def clean(provider: str, value: str) -> str:
    if provider not in PROVIDERS:
        raise KeyError_("unknown provider", 404)
    key = value.strip()
    if not 20 <= len(key) <= 300 or not key.isascii() or not key.isprintable() or any(c.isspace() for c in key):
        raise KeyError_("that does not look like an API key: paste it exactly as the provider shows it")
    return key


class KeyVault:
    def __init__(self, root: Path, sessions: Callable[[], Session]) -> None:
        self._root, self._sessions = root, sessions

    def listing(self, username: str) -> list[dict]:
        with self._sessions() as db:
            rows = {r.provider: r for r in db.scalars(
                select(UserApiKeyRecord).where(UserApiKeyRecord.username == username))}
        return [{"provider": p, "label": label, "saved": p in rows,
                 "last4": rows[p].last4 if p in rows else None,
                 "updated_at": rows[p].updated_at.isoformat() if p in rows else None}
                for p, (_, label) in PROVIDERS.items()]

    def save(self, username: str, provider: str, value: str) -> None:
        key = clean(provider, value)
        cipher = _fernet(self._root).encrypt(key.encode()).decode()
        now = datetime.now(timezone.utc)
        with self._sessions() as db:
            row = db.scalar(select(UserApiKeyRecord).where(UserApiKeyRecord.username == username,
                                                           UserApiKeyRecord.provider == provider))
            if row is None:
                db.add(UserApiKeyRecord(id=uuid.uuid4(), username=username, provider=provider, ciphertext=cipher,
                                        last4=key[-4:], created_at=now, updated_at=now))
            else:
                row.ciphertext, row.last4, row.updated_at = cipher, key[-4:], now
            db.add(WebAuthEventRecord(at=now, username=username[:64], event="api_key_saved", detail=provider))
            db.commit()

    def remove(self, username: str, provider: str) -> None:
        if provider not in PROVIDERS:
            raise KeyError_("unknown provider", 404)
        with self._sessions() as db:
            db.execute(delete(UserApiKeyRecord).where(UserApiKeyRecord.username == username,
                                                      UserApiKeyRecord.provider == provider))
            db.add(WebAuthEventRecord(at=datetime.now(timezone.utc), username=username[:64],
                                      event="api_key_removed", detail=provider))
            db.commit()

    def environment(self, username: str) -> dict[str, str]:
        """{ENV_VAR: key} for this person's saved keys, to put in one job's environment."""
        with self._sessions() as db:
            rows = list(db.scalars(select(UserApiKeyRecord).where(UserApiKeyRecord.username == username)))
        fernet, out = None, {}
        for row in rows:
            fernet = fernet or _fernet(self._root)
            try:
                out[PROVIDERS[row.provider][0]] = fernet.decrypt(row.ciphertext.encode()).decode()
            except (InvalidToken, KeyError):
                continue            # saved under another vault key: treated as not saved
        return out

