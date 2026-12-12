import asyncio
import struct
from datetime import datetime, timezone

import pytest

from quantforge.prices import feed
from quantforge.prices.auth import TokenExpired

NOW = datetime(2026, 12, 9, 4, 0, tzinfo=timezone.utc)


# ── a tiny protobuf encoder, for building the messages Upstox would send ─────

def varint(n: int) -> bytes:
    out = b""
    while True:
        byte, n = n & 0x7F, n >> 7
        out += bytes([byte | (0x80 if n else 0)])
        if not n:
            return out


def field_bytes(number: int, payload: bytes) -> bytes:
    return varint(number << 3 | 2) + varint(len(payload)) + payload


def ltpc(ltp: float, ltt: int = 0, cp: float = 0.0) -> bytes:
    body = varint(1 << 3 | 1) + struct.pack("<d", ltp)
    if ltt:
        body += varint(2 << 3) + varint(ltt)
    if cp:
        body += varint(4 << 3 | 1) + struct.pack("<d", cp)
    return body


def message(kind: int, prices: dict[str, bytes]) -> bytes:
    out = varint(1 << 3) + varint(kind)
    for key, price_body in prices.items():
        entry = field_bytes(1, key.encode()) + field_bytes(2, field_bytes(1, price_body))
        out += field_bytes(2, entry)
    return out


# ── decoding ────────────────────────────────────────────────────────────────

def test_a_live_message_gives_price_previous_close_and_time():
    data = message(1, {"NSE_EQ|INE002A01018": ltpc(1234.5, ltt=1_765_000_000_000, cp=1200.0)})
    [tick] = feed.decode(data, NOW)
    assert tick.key == "NSE_EQ|INE002A01018" and tick.ltp == 1234.5 and tick.prev_close == 1200.0
    assert tick.traded_at == datetime.fromtimestamp(1_765_000_000, tz=timezone.utc)
    assert tick.received_at == NOW


def test_the_first_snapshot_counts_as_prices_too():
    assert len(feed.decode(message(0, {"NSE_INDEX|Nifty 200": ltpc(15000.0)}), NOW)) == 1


def test_market_info_messages_give_no_prices():
    assert feed.decode(message(2, {"NSE_EQ|X": ltpc(10.0)}), NOW) == []


@pytest.mark.parametrize("price", [0.0, -5.0, float("nan")])
def test_a_price_that_is_not_positive_is_dropped(price):
    assert feed.decode(message(1, {"NSE_EQ|X": ltpc(price)}), NOW) == []


def test_several_instruments_in_one_message():
    data = message(1, {"NSE_EQ|A": ltpc(1.0), "NSE_EQ|B": ltpc(2.0)})
    assert {t.key: t.ltp for t in feed.decode(data, NOW)} == {"NSE_EQ|A": 1.0, "NSE_EQ|B": 2.0}


def test_no_previous_close_is_none_not_zero():
    [tick] = feed.decode(message(1, {"NSE_EQ|A": ltpc(5.0)}), NOW)
    assert tick.prev_close is None and tick.traded_at is None


@pytest.mark.parametrize("data", [b"\x08", b"\x12\xff\xff\xff\x7f", b"\x0f", b"\x08\x01\x12\x05abc", b"\xff" * 20])
def test_garbage_raises_a_decode_error_and_nothing_else(data):
    with pytest.raises(feed.DecodeError):
        feed.decode(data, NOW)


def test_the_subscription_asks_for_last_price_mode():
    import json

    body = json.loads(feed.subscription(["NSE_EQ|A"]))
    assert body["method"] == "sub" and body["data"] == {"mode": "ltpc", "instrumentKeys": ["NSE_EQ|A"]}


def test_the_newest_tick_per_key_wins_in_the_buffer():
    buffer = feed.LatestBuffer()
    first = feed.Tick("K", 1.0, None, None, NOW)
    second = feed.Tick("K", 2.0, None, None, NOW)
    buffer.add([first, second])
    assert [t.ltp for t in buffer.drain()] == [2.0] and len(buffer) == 0


# ── sessions ────────────────────────────────────────────────────────────────

class FakeSocket:
    def __init__(self, messages, then=None):
        self.sent, self._messages, self._then = [], list(messages), then

    async def send(self, data):
        self.sent.append(data)

    async def recv(self):
        if self._messages:
            item = self._messages.pop(0)
            if isinstance(item, BaseException):
                raise item
            return item
        if self._then:
            raise self._then
        await asyncio.sleep(10)          # a quiet market: the timeout fires

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def run(coro):
    return asyncio.run(coro)


def test_a_session_subscribes_reads_and_flushes_what_it_got():
    socket = FakeSocket([message(1, {"NSE_EQ|A": ltpc(1.0)}), message(1, {"NSE_EQ|A": ltpc(2.0)}), b"junk-\xff"],
                        then=EOFError("closed"))
    stored, stats, clock = [], feed.FeedStats(), Clock()
    with pytest.raises(EOFError):
        run(feed.session(keys=["NSE_EQ|A"], connect=lambda: socket, in_session=lambda: True,
                         sink=stored.append, flush_seconds=100, recv_timeout=1, monotonic=clock, stats=stats))
    assert socket.sent and b"NSE_EQ|A" in socket.sent[0]
    assert [t.ltp for batch in stored for t in batch] == [2.0]       # the last one for the key
    assert stats.messages == 3 and stats.skipped_messages == 1 and stats.ticks == 2 and stats.sessions == 1


def test_a_flush_happens_each_time_the_interval_has_passed():
    socket = FakeSocket([message(1, {"NSE_EQ|A": ltpc(1.0)}), message(1, {"NSE_EQ|A": ltpc(2.0)})],
                        then=EOFError())
    stored, clock = [], Clock()

    def tick_clock_then_sink(batch):
        stored.append([t.ltp for t in batch])

    calls = iter([True, True, False])
    original = socket.recv

    async def recv():
        clock.t += 2.0
        return await original()

    socket.recv = recv
    run(feed.session(keys=["K"], connect=lambda: socket, in_session=lambda: next(calls),
                     sink=tick_clock_then_sink, flush_seconds=1.5, recv_timeout=1, monotonic=clock,
                     stats=feed.FeedStats()))
    assert stored == [[1.0], [2.0]]


def test_it_stops_reading_when_the_market_closes_and_keeps_what_it_has():
    socket = FakeSocket([message(1, {"NSE_EQ|A": ltpc(7.0)})])
    flags, stored = iter([True, False]), []
    run(feed.session(keys=["K"], connect=lambda: socket, in_session=lambda: next(flags), sink=stored.append,
                     flush_seconds=100, recv_timeout=1, monotonic=Clock(), stats=feed.FeedStats()))
    assert [t.ltp for b in stored for t in b] == [7.0]


def test_a_quiet_market_times_out_and_checks_the_hours_again():
    socket = FakeSocket([])
    flags = iter([True, True, False])
    stats = feed.FeedStats()
    run(feed.session(keys=["K"], connect=lambda: socket, in_session=lambda: next(flags), sink=lambda b: None,
                     flush_seconds=1, recv_timeout=0.01, monotonic=Clock(), stats=stats))
    assert stats.messages == 0 and stats.sessions == 1


# ── keeping sessions going ──────────────────────────────────────────────────

def test_failures_are_retried_then_paused_then_counted():
    sleeps, logs, stats = [], [], feed.FeedStats()
    attempts = {"n": 0}

    async def make_session():
        attempts["n"] += 1
        if attempts["n"] <= 4:
            raise ConnectionError("down")

    async def sleep(seconds):
        sleeps.append(seconds)

    async def wait_for_session():
        raise AssertionError("market is open")

    stops = iter([False] * 5 + [True])
    run(feed.run_forever(make_session=make_session, in_session=lambda: True, wait_for_session=wait_for_session,
                         sleep=sleep, delay=5, max_failures=3, long_pause=300, stats=stats,
                         stop=lambda: next(stops), log=logs.append))
    assert sleeps == [5, 5, 300, 5]             # two short, a long pause after three in a row, then short again
    assert stats.failures == 4 and any("too many" in line for line in logs)


def test_an_expired_token_ends_the_run_with_a_clear_message():
    async def make_session():
        raise TokenExpired("no")

    with pytest.raises(feed.FeedStopped, match="prices login"):
        run(feed.run_forever(make_session=make_session, in_session=lambda: True, wait_for_session=None,
                             sleep=None, delay=1, max_failures=3, long_pause=1, stats=feed.FeedStats()))


def test_outside_market_hours_it_waits_instead_of_connecting():
    waited, stops = [], iter([False, False, True])

    async def wait_for_session():
        waited.append(1)

    async def make_session():
        raise AssertionError("must not connect")

    run(feed.run_forever(make_session=make_session, in_session=lambda: False, wait_for_session=wait_for_session,
                         sleep=None, delay=1, max_failures=3, long_pause=1, stats=feed.FeedStats(),
                         stop=lambda: next(stops)))
    assert len(waited) == 2


def test_a_clean_session_resets_the_failure_count():
    results = iter([ConnectionError(), None, ConnectionError(), ConnectionError(), None])
    slept, stops = [], iter([False] * 5 + [True])

    async def make_session():
        outcome = next(results)
        if outcome:
            raise outcome

    async def sleep(s):
        slept.append(s)

    run(feed.run_forever(make_session=make_session, in_session=lambda: True, wait_for_session=None, sleep=sleep,
                         delay=1, max_failures=3, long_pause=99, stats=feed.FeedStats(), stop=lambda: next(stops)))
    assert slept == [1, 1, 1]                   # never reached three in a row


# ── against a real websocket server on this machine ─────────────────────────

def test_the_session_works_over_a_real_websocket():
    import websockets

    from tests.prices.test_feed import ltpc, message  # noqa: F401 - same module, explicit for clarity

    received = []

    async def scenario():
        async def handler(connection):
            received.append(await connection.recv())                      # the subscription
            await connection.send(message(0, {"NSE_INDEX|Nifty 200": ltpc(24000.5, cp=23900.0)}))
            await connection.send(message(1, {"NSE_EQ|A": ltpc(101.0)}))
            await connection.send(b"\xff\xff garbage")
            await connection.send(message(1, {"NSE_EQ|A": ltpc(102.0)}))
            await asyncio.sleep(0.3)
            await connection.close()

        async with websockets.serve(handler, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            stored, stats = [], feed.FeedStats()
            try:
                await feed.session(
                    keys=["NSE_EQ|A", "NSE_INDEX|Nifty 200"],
                    connect=lambda: websockets.connect(f"ws://127.0.0.1:{port}"),
                    in_session=lambda: True, sink=stored.append, flush_seconds=0.05, recv_timeout=2,
                    monotonic=__import__("time").monotonic, stats=stats)
            except websockets.exceptions.ConnectionClosed:
                pass                                                       # the server hung up: a retryable drop
            return stored, stats

    stored, stats = asyncio.run(scenario())
    last = {t.key: t.ltp for batch in stored for t in batch}
    assert last == {"NSE_INDEX|Nifty 200": 24000.5, "NSE_EQ|A": 102.0}
    assert stats.skipped_messages == 1 and b"NSE_EQ|A" in received[0]


def test_the_run_ends_when_no_session_is_left_today_instead_of_waiting_for_tomorrow():
    waited = []

    async def wait_for_session():
        waited.append(1)

    run(feed.run_forever(make_session=None, in_session=lambda: False, wait_for_session=wait_for_session,
                         sleep=None, delay=0, max_failures=1, long_pause=0, stats=feed.FeedStats(),
                         done=lambda: True))
    assert waited == []


def test_before_the_open_it_still_waits_for_today_s_session():
    answers = iter([False, False])     # not open, and today's session is still to come
    calls = {"waits": 0}

    async def wait_for_session():
        calls["waits"] += 1

    state = {"stop": False}

    async def fake_wait():
        await wait_for_session()
        state["stop"] = True

    run(feed.run_forever(make_session=None, in_session=lambda: False, wait_for_session=fake_wait,
                         sleep=None, delay=0, max_failures=1, long_pause=0, stats=feed.FeedStats(),
                         stop=lambda: state["stop"], done=lambda: next(answers)))
    assert calls["waits"] == 1
