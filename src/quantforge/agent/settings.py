# src/quantforge/agent/settings.py
"""
Per-account operating settings: frozen or not, and alert thresholds.

    <accounts_dir>/<id>/settings.json           the current settings, replaced atomically
    <accounts_dir>/<id>/settings_history.jsonl  every change, appended and never rewritten

These are operating settings, not strategy rules. They never change what a
strategy trades; a frozen account is simply not advanced until it is unfrozen.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from quantforge.backtesting.data.nse import _write_atomic


class SettingsError(ValueError):
    """The settings cannot be read or changed."""


class AccountSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int = 0
    frozen: bool = False
    frozen_reason: str | None = None
    alerts: dict[str, float] = Field(default_factory=dict)
    updated_at: str | None = None
    updated_by: str | None = None


def _folder(accounts_dir: Path, account: str) -> Path:
    folder = accounts_dir / account
    if not (folder / "account.json").is_file():
        raise SettingsError(f"no paper account {account!r}")
    return folder


def load_settings(accounts_dir: Path, account: str, alert_defaults: dict[str, float]) -> AccountSettings:
    folder = _folder(accounts_dir, account)
    path = folder / "settings.json"
    if not path.is_file():
        return AccountSettings(alerts=dict(alert_defaults))
    try:
        return AccountSettings.model_validate_json(path.read_text(encoding="utf-8"))
    except ValueError as error:
        raise SettingsError(f"{path} is damaged; it is not replaced silently") from error


def change_settings(
    accounts_dir: Path, account: str, alert_defaults: dict[str, float], *, by: str, tool: str,
    reason: str, mutate: Callable[[AccountSettings], str], now: datetime | None = None,
) -> AccountSettings:
    """Apply `mutate` (which returns a one-line description), save, and append to the history."""
    folder = _folder(accounts_dir, account)
    current = load_settings(accounts_dir, account, alert_defaults)
    updated = current.model_copy(deep=True)
    description = mutate(updated)
    stamp = (now or datetime.now(timezone.utc)).isoformat()
    updated.version, updated.updated_at, updated.updated_by = current.version + 1, stamp, by
    _write_atomic(folder / "settings.json", updated.model_dump_json(indent=2).encode("utf-8"))
    entry = {"version": updated.version, "at": stamp, "by": by, "tool": tool, "change": description,
             "reason": reason}
    with open(folder / "settings_history.jsonl", "a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, sort_keys=True) + "\n")
    return updated
