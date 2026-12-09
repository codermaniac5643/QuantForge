# src/quantforge/prices/config.py
"""config/prices.json, validated. Nothing about the feed is hard-coded elsewhere."""

from __future__ import annotations

import json
from datetime import time
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, field_validator


class _Block(BaseModel):
    model_config = ConfigDict(extra="forbid")


class UpstoxUrls(_Block):
    login_url: str
    token_url: str
    profile_url: str
    feed_authorize_url: str
    instruments_url: str
    timeout_seconds: float = Field(gt=0)
    max_instrument_file_bytes: int = Field(gt=0)

    @field_validator("login_url", "token_url", "profile_url", "feed_authorize_url", "instruments_url")
    @classmethod
    def _https(cls, value: str) -> str:
        if not value.startswith("https://"):
            raise ValueError("must be an https address")
        return value


class Files(_Block):
    folder: str
    token: str
    instruments: str
    instruments_max_age_hours: float = Field(gt=0)


class Session(_Block):
    timezone: str
    connect_from: time
    close_at: time
    recv_timeout_seconds: float = Field(gt=0)


class Reconnect(_Block):
    delay_seconds: float = Field(ge=0)
    max_consecutive_failures: int = Field(ge=1)
    long_pause_seconds: float = Field(ge=0)


class Storage(_Block):
    flush_seconds: float = Field(gt=0)
    stale_after_seconds: float = Field(gt=0)


class Callback(_Block):
    timeout_seconds: float = Field(gt=0)


class PricesConfig(_Block):
    upstox: UpstoxUrls
    files: Files
    session: Session
    reconnect: Reconnect
    storage: Storage
    always_subscribe: list[str]
    callback: Callback

    def path(self, name: str, root: Path | None = None) -> Path:
        return (root or Path.cwd()) / self.files.folder / getattr(self.files, name)


def load_prices_config(config_dir: Path) -> PricesConfig:
    return PricesConfig.model_validate(json.loads((config_dir / "prices.json").read_text(encoding="utf-8")))
