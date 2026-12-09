# src/quantforge/prices/instruments.py
"""
Upstox's public NSE instrument list: which key to subscribe for which symbol.

An equity key looks like NSE_EQ|INE002A01018 (segment and ISIN); an index key like
NSE_INDEX|Nifty 200. The file needs no login. It is downloaded again when it is older
than the configured age, with a size cap, and only the fields we use are read.
"""

from __future__ import annotations

import gzip
import json
import os
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import httpx

from quantforge.prices.config import PricesConfig


class InstrumentError(Exception):
    pass


@dataclass(frozen=True)
class Instruments:
    equities: dict[str, str]        # NSE symbol (upper case) -> instrument key
    indices: dict[str, str]         # index name (upper case) -> instrument key
    names: dict[str, str]           # instrument key -> symbol or index name, for display

    def key_for(self, symbol: str) -> str | None:
        return self.equities.get(symbol.strip().upper())

    def suggestions(self, text: str, limit: int = 5) -> list[str]:
        term = text.strip().upper()
        return [s for s in sorted(self.equities) if s.startswith(term)][:limit]


def parse(raw: bytes) -> Instruments:
    try:
        rows = json.loads(gzip.decompress(raw).decode("utf-8"))
        equities, indices, names = {}, {}, {}
        for row in rows:
            segment, kind, key = row.get("segment"), row.get("instrument_type"), row.get("instrument_key")
            if not isinstance(key, str):
                continue
            if segment == "NSE_EQ" and kind == "EQ":
                symbol = str(row["trading_symbol"]).strip().upper()
                equities.setdefault(symbol, key)
                names[key] = symbol
            elif segment == "NSE_INDEX":
                name = str(row["name"]).strip()
                indices[name.upper()] = key
                names[key] = name
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        raise InstrumentError(f"the instrument file could not be read ({type(error).__name__})") from error
    if not equities:
        raise InstrumentError("the instrument file has no NSE equities")
    return Instruments(equities, indices, names)


def _fresh(path: Path, max_age_hours: float, now: float) -> bool:
    try:
        return now - path.stat().st_mtime < max_age_hours * 3600
    except OSError:
        return False


def download(config: PricesConfig, path: Path, client: httpx.Client | None = None) -> None:
    cap = config.upstox.max_instrument_file_bytes
    own = client is None
    client = client or httpx.Client(timeout=config.upstox.timeout_seconds, follow_redirects=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temp = tempfile.mkstemp(dir=path.parent, prefix=".instruments-")
    try:
        with os.fdopen(handle, "wb") as out, client.stream("GET", config.upstox.instruments_url) as response:
            if response.status_code != 200:
                raise InstrumentError(f"the instrument list download failed (HTTP {response.status_code})")
            size = 0
            for chunk in response.iter_bytes():
                size += len(chunk)
                if size > cap:
                    raise InstrumentError("the instrument file is larger than the allowed size")
                out.write(chunk)
        os.replace(temp, path)
    except httpx.HTTPError as error:
        raise InstrumentError(f"could not download the instrument list: {type(error).__name__}") from error
    finally:
        Path(temp).unlink(missing_ok=True)
        if own:
            client.close()


def load(config: PricesConfig, root: Path | None = None, client: httpx.Client | None = None,
         clock: Callable[[], float] = time.time) -> Instruments:
    path = config.path("instruments", root)
    if not _fresh(path, config.files.instruments_max_age_hours, clock()):
        try:
            download(config, path, client)
        except InstrumentError:
            if not path.exists():
                raise                      # an old copy is better than none
    try:
        return parse(path.read_bytes())
    except OSError as error:
        raise InstrumentError(f"cannot read {path}: {error}") from error
