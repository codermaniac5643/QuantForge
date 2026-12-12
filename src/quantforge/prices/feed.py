# src/quantforge/prices/feed.py
"""
The live feed: decode Upstox's binary messages and keep a websocket session going.

Messages are protobuf (schema: MarketDataFeed.proto beside this file). Only what we use
is read, with a small wire-format reader, so nothing depends on generated code:

    FeedResponse { type=1 (0 initial, 1 live, 2 market info); feeds=2 (map key -> Feed) }
    Feed         { ltpc=1 }
    LTPC         { ltp=1 (double); ltt=2 (epoch ms); ltq=3; cp=4 (double, previous close) }

Bytes from the network are untrusted: any malformed message is skipped and counted.
"""

from __future__ import annotations

import asyncio
import struct
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone

_MAX_DEPTH_BYTES = 4_000_000


@dataclass(frozen=True)
class Tick:
    key: str
    ltp: float
    prev_close: float | None
    traded_at: datetime | None
    received_at: datetime


class DecodeError(ValueError):
    pass


def _varint(data: bytes, i: int) -> tuple[int, int]:
    shift = value = 0
    while True:
        if i >= len(data) or shift > 63:
            raise DecodeError("bad varint")
        byte = data[i]
        i += 1
        value |= (byte & 0x7F) << shift
        if not byte & 0x80:
            return value, i
        shift += 7


def _fields(data: bytes):
    """Yield (field number, wire type, value) where value is int, bytes, or 8 raw bytes."""
    i = 0
    while i < len(data):
        tag, i = _varint(data, i)
        number, wire = tag >> 3, tag & 7
        if wire == 0:
            value, i = _varint(data, i)
        elif wire == 1:
            if i + 8 > len(data):
                raise DecodeError("short fixed64")
            value, i = data[i:i + 8], i + 8
        elif wire == 2:
            length, i = _varint(data, i)
            if i + length > len(data):
                raise DecodeError("short field")
            value, i = data[i:i + length], i + length
        elif wire == 5:
            if i + 4 > len(data):
                raise DecodeError("short fixed32")
            value, i = data[i:i + 4], i + 4
        else:
            raise DecodeError(f"unsupported wire type {wire}")
        yield number, wire, value


def _double(raw: bytes) -> float:
    return struct.unpack("<d", raw)[0]


def _ltpc(data: bytes) -> tuple[float | None, int | None, float | None]:
    ltp = ltt = cp = None
    for number, wire, value in _fields(data):
        if number == 1 and wire == 1:
            ltp = _double(value)
        elif number == 2 and wire == 0:
            ltt = value
        elif number == 4 and wire == 1:
            cp = _double(value)
    return ltp, ltt, cp


def decode(data: bytes, received_at: datetime) -> list[Tick]:
    """The ticks in one message. Market-info messages and feeds without a price give none."""
    if len(data) > _MAX_DEPTH_BYTES:
        raise DecodeError("message too large")
    kind, entries = None, []
    for number, wire, value in _fields(data):
        if number == 1 and wire == 0:
            kind = value
        elif number == 2 and wire == 2:
            entries.append(value)
    if kind not in (0, 1):
        return []
    ticks = []
    for entry in entries:
        key, feed = None, None
        for number, wire, value in _fields(entry):
            if number == 1 and wire == 2:
                key = value.decode("utf-8")
            elif number == 2 and wire == 2:
                feed = value
        if key is None or feed is None:
            continue
        for number, wire, value in _fields(feed):
            if number == 1 and wire == 2:
                ltp, ltt, cp = _ltpc(value)
                if ltp is None or ltp != ltp or ltp <= 0:
                    continue
                at = None
                if ltt:
                    try:
                        at = datetime.fromtimestamp(ltt / 1000, tz=timezone.utc)
                    except (OverflowError, OSError, ValueError):
                        at = None
                ticks.append(Tick(key, ltp, cp if cp and cp > 0 else None, at, received_at))
    return ticks


def subscription(keys: list[str], guid: str = "quantforge-prices") -> bytes:
    import json

    return json.dumps({"guid": guid, "method": "sub",
                       "data": {"mode": "ltpc", "instrumentKeys": keys}}).encode("utf-8")


# ── Sessions ─────────────────────────────────────────────────────────────────

class LatestBuffer:
    """The newest tick per key since the last flush."""

    def __init__(self) -> None:
        self._latest: dict[str, Tick] = {}

    def add(self, ticks: list[Tick]) -> None:
        for tick in ticks:
            self._latest[tick.key] = tick

    def drain(self) -> list[Tick]:
        ticks, self._latest = list(self._latest.values()), {}
        return ticks

    def __len__(self) -> int:
        return len(self._latest)


@dataclass
class FeedStats:
    sessions: int = 0
    messages: int = 0
    ticks: int = 0
    skipped_messages: int = 0
    failures: int = 0
    notes: list[str] = field(default_factory=list)


class FeedStopped(Exception):
    """The runner will not carry on by itself (for example, the token expired)."""


async def session(
    *, keys: list[str], connect: Callable[[], object], in_session: Callable[[], bool],
    sink: Callable[[list[Tick]], None], flush_seconds: float, recv_timeout: float,
    now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    monotonic: Callable[[], float], stats: FeedStats,
) -> None:
    """One websocket session: subscribe, read until the market closes or the link drops."""
    buffer = LatestBuffer()
    last_flush = monotonic()
    async with connect() as socket:                       # raises on failure to connect
        await socket.send(subscription(keys))
        stats.sessions += 1
        try:
            while in_session():
                try:
                    message = await asyncio.wait_for(socket.recv(), recv_timeout)
                except asyncio.TimeoutError:
                    message = None
                if isinstance(message, bytes):
                    stats.messages += 1
                    try:
                        ticks = decode(message, now())
                    except (DecodeError, UnicodeDecodeError, struct.error):
                        stats.skipped_messages += 1
                        ticks = []
                    stats.ticks += len(ticks)
                    buffer.add(ticks)
                if len(buffer) and monotonic() - last_flush >= flush_seconds:
                    sink(buffer.drain())
                    last_flush = monotonic()
        finally:
            if len(buffer):
                sink(buffer.drain())


async def run_forever(
    *, make_session: Callable[[], object], in_session: Callable[[], bool],
    wait_for_session: Callable[[], object], sleep: Callable[[float], object],
    delay: float, max_failures: int, long_pause: float, stats: FeedStats,
    stop: Callable[[], bool] = lambda: False, log: Callable[[str], None] = lambda m: None,
    done: Callable[[], bool] = lambda: False,
) -> None:
    """
    Keep sessions going through market hours. A dropped link is retried after `delay`;
    after `max_failures` in a row, wait `long_pause`. An expired token ends the run.
    When `done()` is true outside market hours (no session is left today), the run ends
    instead of waiting for the next one.
    """
    from quantforge.prices.auth import TokenExpired

    failures = 0
    while not stop():
        if not in_session():
            if done():
                return
            await wait_for_session()
            continue
        try:
            await make_session()
            failures = 0
        except TokenExpired as error:
            raise FeedStopped("the Upstox token has expired: run `quantforge prices login`") from error
        except asyncio.CancelledError:
            raise
        except Exception as error:  # noqa: BLE001 - any drop is retried, none is silent
            failures += 1
            stats.failures += 1
            log(f"feed dropped ({type(error).__name__}), failure {failures}/{max_failures}")
            if failures >= max_failures:
                log(f"too many failures in a row; waiting {long_pause:.0f}s")
                await sleep(long_pause)
                failures = 0
            else:
                await sleep(delay)
