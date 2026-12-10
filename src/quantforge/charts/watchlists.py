# src/quantforge/charts/watchlists.py
"""
Your own chart watchlists: {"lists": {name: ["SYMBOL", ...]}} in <data_dir>/charts/watchlists.json.
Lists made from the paper accounts (held now, traded) are not stored: they are derived.
"""

from __future__ import annotations

import json
from pathlib import Path

from quantforge.backtesting.data.nse import _write_atomic

MAX_LISTS, MAX_ITEMS, MAX_NAME = 50, 500, 40
DEFAULT = {"lists": {"My list": []}}


def load(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data.get("lists"), dict):
            return {"lists": {str(k): [str(s) for s in v if isinstance(s, str)]
                              for k, v in data["lists"].items() if isinstance(v, list)}}
    except (OSError, ValueError, AttributeError):
        pass
    return json.loads(json.dumps(DEFAULT))


def validate(payload: object, known: set[str]) -> dict:
    """Known symbols only, de-duplicated, bounded. Raises ValueError when unusable."""
    lists = payload.get("lists") if isinstance(payload, dict) else None
    if not isinstance(lists, dict) or not lists:
        raise ValueError('expected {"lists": {name: [symbols]}}')
    if len(lists) > MAX_LISTS:
        raise ValueError(f"at most {MAX_LISTS} lists")
    out: dict[str, list[str]] = {}
    for name, items in lists.items():
        name = str(name).strip()[:MAX_NAME]
        if not name or not isinstance(items, list):
            raise ValueError("every list needs a name and an array of symbols")
        clean: list[str] = []
        for item in items[:MAX_ITEMS]:
            symbol = str(item.get("symbol", "") if isinstance(item, dict) else item).strip().upper()
            if symbol in known and symbol not in clean:
                clean.append(symbol)
        out[name] = clean
    return {"lists": out}


def save(path: Path, payload: object, known: set[str]) -> dict:
    data = validate(payload, known)
    _write_atomic(path, json.dumps(data, indent=1).encode("utf-8"))
    return data
