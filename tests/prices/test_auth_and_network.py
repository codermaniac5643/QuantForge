import gzip
import json
import os
import socket
import stat
import threading
import time
import urllib.error
import urllib.request
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import httpx
import pytest

from quantforge.prices import auth, connection, instruments
from quantforge.prices.config import PricesConfig, load_prices_config
from quantforge.prices.hours import MarketClock
from quantforge.prices.subscribe import build, held_symbols

CONFIG = load_prices_config(Path(__file__).resolve().parents[2] / "config")
CREDS = auth.AppCredentials("key123", "secret456", "http://127.0.0.1:8000/callback")


def client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


# ── config ──────────────────────────────────────────────────────────────────

def test_the_real_config_loads_and_every_address_is_https():
    assert CONFIG.upstox.feed_authorize_url.startswith("https://") and CONFIG.always_subscribe


def test_a_plain_http_address_in_the_config_is_refused():
    raw = json.loads((Path(__file__).resolve().parents[2] / "config" / "prices.json").read_text())
    raw["upstox"]["token_url"] = "http://api.upstox.com/token"
    with pytest.raises(ValueError):
        PricesConfig.model_validate(raw)


# ── credentials and the login link ──────────────────────────────────────────

def settings(**kw):
    base = dict(upstox_api_key="key123", upstox_api_secret="secret456",
                upstox_redirect_uri="http://127.0.0.1:8000/callback")
    base.update(kw)
    return SimpleNamespace(**base)


def test_missing_keys_are_named_without_showing_values():
    with pytest.raises(auth.AuthError, match="UPSTOX_API_KEY, UPSTOX_API_SECRET"):
        auth.AppCredentials.from_settings(settings(upstox_api_key=None, upstox_api_secret=""))


@pytest.mark.parametrize("uri", ["https://127.0.0.1:8000/callback", "http://evil.example.com/callback"])
def test_the_redirect_must_be_a_local_http_address(uri):
    with pytest.raises(auth.AuthError, match="local http address"):
        auth.AppCredentials.from_settings(settings(upstox_redirect_uri=uri))


def test_the_hosted_app_may_use_its_own_https_callback_and_nothing_else():
    ok = auth.AppCredentials.from_settings(settings(upstox_redirect_uri="https://quantforge.onrender.com/prices/callback"))
    assert ok.redirect_uri.endswith("/prices/callback")
    for uri in ("https://quantforge.onrender.com/other", "http://quantforge.onrender.com/prices/callback"):
        with pytest.raises(auth.AuthError):
            auth.AppCredentials.from_settings(settings(upstox_redirect_uri=uri))


def test_the_login_link_carries_the_client_the_redirect_and_the_state():
    url = auth.login_url(CONFIG.upstox, CREDS, "abc_DEF-1")
    assert url.startswith(CONFIG.upstox.login_url + "?response_type=code")
    assert "client_id=key123" in url and "state=abc_DEF-1" in url
    assert "redirect_uri=http%3A%2F%2F127.0.0.1%3A8000%2Fcallback" in url and "secret456" not in url


def test_each_login_gets_its_own_unguessable_state():
    assert auth.new_state() != auth.new_state() and len(auth.new_state()) >= 24


# ── exchanging the code ─────────────────────────────────────────────────────

def test_the_code_becomes_a_token():
    seen = {}

    def handler(request):
        seen["body"] = request.content.decode()
        return httpx.Response(200, json={"access_token": "TOK"})

    assert auth.exchange_code(CONFIG.upstox, CREDS, "the-code", client(handler)) == "TOK"
    assert "grant_type=authorization_code" in seen["body"] and "code=the-code" in seen["body"]


def test_a_refused_code_error_does_not_repeat_the_reply_body():
    def handler(request):
        return httpx.Response(400, text="invalid code the-code secret456")

    with pytest.raises(auth.AuthError) as error:
        auth.exchange_code(CONFIG.upstox, CREDS, "the-code", client(handler))
    assert "400" in str(error.value) and "secret456" not in str(error.value) and "the-code" not in str(error.value)


@pytest.mark.parametrize("body", [{}, {"access_token": ""}, {"access_token": 5}])
def test_a_reply_without_a_usable_token_is_an_error(body):
    with pytest.raises(auth.AuthError):
        auth.exchange_code(CONFIG.upstox, CREDS, "c", client(lambda r: httpx.Response(200, json=body)))


def test_a_network_failure_is_reported_without_details():
    def handler(request):
        raise httpx.ConnectError("boom secret456")

    with pytest.raises(auth.AuthError) as error:
        auth.exchange_code(CONFIG.upstox, CREDS, "c", client(handler))
    assert "secret456" not in str(error.value)


@pytest.mark.parametrize("status,expected", [(200, True), (401, False), (500, None)])
def test_token_validity_distinguishes_expired_from_unknown(status, expected):
    assert auth.token_is_valid(CONFIG.upstox, "t", client(lambda r: httpx.Response(status))) is expected


def test_token_validity_is_unknown_when_upstox_is_unreachable():
    def handler(request):
        raise httpx.ConnectError("down")

    assert auth.token_is_valid(CONFIG.upstox, "t", client(handler)) is None


# ── the token file ──────────────────────────────────────────────────────────

def test_the_token_file_is_readable_by_the_owner_only(tmp_path):
    store = auth.TokenStore(tmp_path / "sub" / "token.json")
    store.save("TOK")
    assert store.load() == "TOK" and store.saved_at() is not None
    assert stat.S_IMODE(os.stat(store.path).st_mode) == 0o600
    assert [p.name for p in store.path.parent.iterdir()] == ["token.json"]      # no temp files left


@pytest.mark.parametrize("content", ["", "not json", '{"access_token": 3}', '{"x": 1}'])
def test_a_damaged_token_file_means_no_token(tmp_path, content):
    path = tmp_path / "t.json"
    path.write_text(content)
    assert auth.TokenStore(path).load() is None


def test_a_missing_token_file_means_no_token(tmp_path):
    assert auth.TokenStore(tmp_path / "none.json").load() is None


# ── the one-shot local server ───────────────────────────────────────────────

def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def get(url: str) -> int:
    try:
        return urllib.request.urlopen(url, timeout=5).status
    except urllib.error.HTTPError as error:
        return error.code


def test_the_callback_accepts_only_the_right_state_and_path():
    port = free_port()
    redirect = f"http://127.0.0.1:{port}/callback"
    result, codes = {}, []

    def serve():
        result["code"] = auth.capture_code(redirect, "STATE", timeout=10)

    thread = threading.Thread(target=serve)
    thread.start()
    time.sleep(0.5)
    base = f"http://127.0.0.1:{port}"
    codes.append(get(base + "/other?code=X&state=STATE"))           # wrong path
    codes.append(get(base + "/callback?code=X&state=WRONG"))        # wrong state
    codes.append(get(base + "/callback?state=STATE"))               # no code
    codes.append(get(base + "/callback?code=GOOD&state=STATE"))
    thread.join(10)
    assert codes == [404, 400, 400, 200] and result["code"] == "GOOD"


def test_the_callback_gives_up_when_nothing_arrives():
    with pytest.raises(auth.AuthError, match="no login arrived"):
        auth.capture_code(f"http://127.0.0.1:{free_port()}/callback", "S", timeout=1.2)


def test_a_busy_port_is_reported():
    with socket.socket() as held:
        held.bind(("127.0.0.1", 0))
        held.listen()
        with pytest.raises(auth.AuthError, match="cannot listen"):
            auth.capture_code(f"http://127.0.0.1:{held.getsockname()[1]}/callback", "S", timeout=1)


# ── asking Upstox for the feed address ──────────────────────────────────────

def test_the_feed_address_is_returned_for_a_good_token():
    def handler(request):
        assert request.headers["Authorization"] == "Bearer TOK"
        return httpx.Response(200, json={"data": {"authorized_redirect_uri": "wss://feed.example/x"}})

    assert connection.authorize_feed(CONFIG.upstox, "TOK", client(handler)) == "wss://feed.example/x"


def test_a_401_means_the_token_expired():
    with pytest.raises(auth.TokenExpired):
        connection.authorize_feed(CONFIG.upstox, "T", client(lambda r: httpx.Response(401)))


@pytest.mark.parametrize("response", [
    httpx.Response(500), httpx.Response(200, json={}),
    httpx.Response(200, json={"data": {"authorized_redirect_uri": "ws://insecure/x"}})])
def test_other_replies_are_errors_not_connections(response):
    with pytest.raises(auth.AuthError):
        connection.authorize_feed(CONFIG.upstox, "T", client(lambda r: response))


# ── instruments ─────────────────────────────────────────────────────────────

ROWS = [
    {"segment": "NSE_EQ", "instrument_type": "EQ", "instrument_key": "NSE_EQ|INE002A01018", "trading_symbol": "RELIANCE", "name": "RELIANCE INDUSTRIES LTD"},
    {"segment": "NSE_EQ", "instrument_type": "BE", "instrument_key": "NSE_EQ|INE000B01010", "trading_symbol": "SLOWCO", "name": "x"},
    {"segment": "NSE_FO", "instrument_type": "FUT", "instrument_key": "NSE_FO|1", "trading_symbol": "RELIANCE26DECFUT", "name": "x"},
    {"segment": "NSE_INDEX", "instrument_type": "INDEX", "instrument_key": "NSE_INDEX|Nifty 200", "trading_symbol": "NIFTY 200", "name": "Nifty 200"},
    {"segment": "NSE_EQ", "instrument_type": "EQ", "trading_symbol": "NOKEY", "name": "y"},
]


def packed(rows=ROWS) -> bytes:
    return gzip.compress(json.dumps(rows).encode())


def test_only_equities_and_indices_are_kept():
    found = instruments.parse(packed())
    assert found.equities == {"RELIANCE": "NSE_EQ|INE002A01018"}
    assert found.indices == {"NIFTY 200": "NSE_INDEX|Nifty 200"}
    assert found.key_for(" reliance ") == "NSE_EQ|INE002A01018" and found.key_for("SLOWCO") is None
    assert found.names["NSE_INDEX|Nifty 200"] == "Nifty 200" and found.suggestions("rel") == ["RELIANCE"]


@pytest.mark.parametrize("raw", [b"not gzip", gzip.compress(b"{not json"), gzip.compress(b"[]")])
def test_an_unreadable_or_empty_instrument_file_is_an_error(raw):
    with pytest.raises(instruments.InstrumentError):
        instruments.parse(raw)


def tmp_config(tmp_path, **files):
    raw = json.loads((Path(__file__).resolve().parents[2] / "config" / "prices.json").read_text())
    raw["files"].update(files)
    return PricesConfig.model_validate(raw)


def test_a_fresh_file_is_not_downloaded_again(tmp_path):
    config = tmp_config(tmp_path)
    path = config.path("instruments", tmp_path)
    path.parent.mkdir(parents=True)
    path.write_bytes(packed())
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(200, content=packed())

    assert "RELIANCE" in instruments.load(config, tmp_path, client(handler)).equities and calls == []


def test_a_stale_file_is_downloaded_again(tmp_path):
    config = tmp_config(tmp_path)
    path = config.path("instruments", tmp_path)
    path.parent.mkdir(parents=True)
    path.write_bytes(packed([ROWS[0]]))
    os.utime(path, (1, 1))
    new_rows = ROWS[:1] + [{"segment": "NSE_EQ", "instrument_type": "EQ", "instrument_key": "NSE_EQ|N", "trading_symbol": "NEWCO", "name": "n"}]
    found = instruments.load(config, tmp_path, client(lambda r: httpx.Response(200, content=packed(new_rows))))
    assert "NEWCO" in found.equities


def test_an_old_copy_is_used_when_the_download_fails(tmp_path):
    config = tmp_config(tmp_path)
    path = config.path("instruments", tmp_path)
    path.parent.mkdir(parents=True)
    path.write_bytes(packed())
    os.utime(path, (1, 1))
    assert "RELIANCE" in instruments.load(config, tmp_path, client(lambda r: httpx.Response(500))).equities


def test_with_no_copy_and_no_download_it_is_an_error(tmp_path):
    with pytest.raises(instruments.InstrumentError):
        instruments.load(tmp_config(tmp_path), tmp_path, client(lambda r: httpx.Response(500)))


def test_an_oversized_download_is_refused_and_leaves_nothing_behind(tmp_path):
    raw = json.loads((Path(__file__).resolve().parents[2] / "config" / "prices.json").read_text())
    raw["upstox"]["max_instrument_file_bytes"] = 100
    config = PricesConfig.model_validate(raw)
    with pytest.raises(instruments.InstrumentError, match="larger"):
        instruments.load(config, tmp_path, client(lambda r: httpx.Response(200, content=b"x" * 1000)))
    assert not config.path("instruments", tmp_path).exists()
    assert list(config.path("instruments", tmp_path).parent.iterdir()) == []


# ── market hours ────────────────────────────────────────────────────────────

IST = ZoneInfo("Asia/Kolkata")


def clock_at(moment: datetime, holidays=(), known=True):
    def trading(day: date):
        if not known:
            return None
        return day.weekday() < 5 and day not in holidays

    return MarketClock(CONFIG.session, trading, now=lambda: moment)


def test_the_feed_runs_on_a_trading_day_from_nine_to_three_thirty():
    assert clock_at(datetime(2026, 12, 9, 9, 0, tzinfo=IST)).in_session()          # Wednesday
    assert clock_at(datetime(2026, 12, 9, 15, 30, tzinfo=IST)).in_session()
    assert not clock_at(datetime(2026, 12, 9, 8, 59, tzinfo=IST)).in_session()
    assert not clock_at(datetime(2026, 12, 9, 15, 31, tzinfo=IST)).in_session()


def test_weekends_and_holidays_are_closed():
    assert not clock_at(datetime(2026, 12, 12, 10, 0, tzinfo=IST)).in_session()    # Saturday
    assert not clock_at(datetime(2026, 12, 9, 10, 0, tzinfo=IST), holidays={date(2026, 12, 9)}).in_session()


def test_when_holidays_are_unpublished_weekdays_count_as_trading_days():
    assert clock_at(datetime(2026, 12, 9, 10, 0, tzinfo=IST), known=False).in_session()
    assert not clock_at(datetime(2026, 12, 12, 10, 0, tzinfo=IST), known=False).in_session()


def test_the_clock_reads_the_time_in_india_whatever_the_machine_zone():
    utc_morning = datetime(2026, 12, 9, 3, 45, tzinfo=ZoneInfo("UTC"))             # 09:15 in India
    assert clock_at(utc_morning).in_session()


def test_the_next_start_skips_the_weekend_and_holidays():
    friday_evening = datetime(2026, 12, 11, 16, 0, tzinfo=IST)
    assert clock_at(friday_evening).next_start() == datetime(2026, 12, 14, 9, 0, tzinfo=IST)
    assert clock_at(friday_evening, holidays={date(2026, 12, 14)}).next_start() == datetime(2026, 12, 15, 9, 0, tzinfo=IST)
    assert clock_at(datetime(2026, 12, 9, 8, 0, tzinfo=IST)).seconds_to_next_start() == 3600


def test_no_session_is_left_after_the_close_or_on_a_weekend_or_holiday():
    assert not clock_at(datetime(2026, 12, 9, 8, 0, tzinfo=IST)).finished_for_today()      # before the open
    assert not clock_at(datetime(2026, 12, 9, 15, 30, tzinfo=IST)).finished_for_today()    # at the close
    assert clock_at(datetime(2026, 12, 9, 15, 31, tzinfo=IST)).finished_for_today()
    assert clock_at(datetime(2026, 12, 12, 10, 0, tzinfo=IST)).finished_for_today()        # Saturday
    assert clock_at(datetime(2026, 12, 9, 10, 0, tzinfo=IST), holidays={date(2026, 12, 9)}).finished_for_today()


# ── what to subscribe ───────────────────────────────────────────────────────

def make_accounts(tmp_path, holdings: dict[str, list[str]]) -> Path:
    base = tmp_path / "accounts"
    for account, symbols in holdings.items():
        (base / account).mkdir(parents=True)
        (base / account / "ledger.json").write_text(
            json.dumps({"holdings": [{"asset": s, "units": 1, "price": 1, "value": 1} for s in symbols]}))
    (base / "broken").mkdir()
    (base / "broken" / "ledger.json").write_text("{not json")
    return base


def test_the_subscription_is_the_held_stocks_plus_the_always_keys_and_extras(tmp_path):
    found = instruments.parse(packed(ROWS + [
        {"segment": "NSE_EQ", "instrument_type": "EQ", "instrument_key": "NSE_EQ|T", "trading_symbol": "TATASTEEL", "name": "t"}]))
    base = make_accounts(tmp_path, {"a": ["RELIANCE", "GONECO"], "b": ["RELIANCE", "TATASTEEL"]})
    sub = build(CONFIG, found, base, ["tatasteel", "NOPE"])
    assert sub.keys == ["NSE_INDEX|Nifty 200", "NSE_EQ|INE002A01018", "NSE_EQ|T"]
    assert sub.unmatched == ["GONECO", "NOPE"] and sub.symbols["NSE_EQ|T"] == "TATASTEEL"


def test_an_unknown_always_key_is_reported_not_subscribed(tmp_path):
    found = instruments.parse(packed([ROWS[0]]))
    sub = build(CONFIG, found, tmp_path / "none")
    assert sub.keys == [] and sub.unknown_keys == ["NSE_INDEX|Nifty 200"]


def test_no_accounts_folder_means_nothing_held(tmp_path):
    assert held_symbols(tmp_path / "missing") == []
