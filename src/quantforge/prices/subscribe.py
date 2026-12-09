# src/quantforge/prices/subscribe.py
"""Which instruments to subscribe: what the paper accounts hold, the always-on keys, and extras."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from quantforge.prices.config import PricesConfig
from quantforge.prices.instruments import Instruments


@dataclass(frozen=True)
class Subscription:
    keys: list[str]
    symbols: dict[str, str]          # key -> display name
    unmatched: list[str]             # symbols held or asked for that Upstox has no key for
    unknown_keys: list[str]          # always-subscribe keys not in the instrument file


def held_symbols(accounts_dir: Path) -> list[str]:
    """Symbols currently held by any account, read from the ledgers (read-only)."""
    found: set[str] = set()
    if not accounts_dir.is_dir():
        return []
    for ledger in sorted(accounts_dir.glob("*/ledger.json")):
        try:
            holdings = json.loads(ledger.read_text(encoding="utf-8")).get("holdings", [])
        except (OSError, ValueError):
            continue
        found.update(str(h["asset"]) for h in holdings if isinstance(h, dict) and "asset" in h)
    return sorted(found)


def build(config: PricesConfig, instruments: Instruments, accounts_dir: Path,
          extra_symbols: list[str] | None = None) -> Subscription:
    keys: list[str] = []
    symbols: dict[str, str] = {}
    unmatched: list[str] = []
    unknown: list[str] = []
    for key in config.always_subscribe:
        if key in instruments.names:
            keys.append(key)
            symbols[key] = instruments.names[key]
        else:
            unknown.append(key)
    for symbol in held_symbols(accounts_dir) + [s.strip().upper() for s in extra_symbols or []]:
        key = instruments.key_for(symbol)
        if key is None:
            if symbol not in unmatched:
                unmatched.append(symbol)
        elif key not in symbols:
            keys.append(key)
            symbols[key] = symbol
    return Subscription(keys, symbols, unmatched, unknown)
