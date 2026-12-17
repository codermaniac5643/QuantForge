"""Chart app: frozen design, maths, store, benchmark refresh, watchlists and the web routes."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from quantforge.backtesting.data.store import DatasetError
from quantforge.charts import benchmark, indicators, series, store, watchlists
from quantforge.charts.settings import load_chart_settings
from quantforge.web.server import create_app
from tests.conftest import sign_in

ROOT = Path(__file__).resolve().parents[2]
SETTINGS = load_chart_settings(ROOT / "config")


# ── Design and maths ─────────────────────────────────────────────────────────

def test_the_design_matches_the_post_analysis_snapshot():
    snapshot = json.loads((Path(__file__).parent / "design_snapshot.json").read_text())
    assert json.loads(json.dumps(indicators.design_dict())) == snapshot


def _daily(n=300, start="2024-01-01", seed=1):
    days = pd.bdate_range(start, periods=n)
    close = 100 * np.exp(np.cumsum(np.random.default_rng(seed).normal(0, 0.01, n)))
    return pd.DataFrame({"Open": close, "High": close * 1.01, "Low": close * 0.99, "Close": close,
                         "Volume": np.full(n, 1000.0)}, index=pd.DatetimeIndex(days, name="Date"))


def test_moving_averages_wait_for_their_full_window():
    out = indicators.add_marketsmith_indicators(_daily(), warm=True)
    assert out["SMA21"].iloc[:20].isna().all() and out["SMA21"].iloc[20:].notna().all()
    assert out["EMA26"].iloc[:25].isna().all() and pd.notna(out["EMA26"].iloc[25])
    assert out["VolAvg"].iloc[:49].isna().all() and out["VolAvg"].iloc[49] == 1000


def test_weekly_and_monthly_bars_aggregate_correctly():
    daily = _daily(40)
    week = series.resample(daily, "W")
    first = daily[daily.index <= week.index[0]]
    assert week["Open"].iloc[0] == first["Open"].iloc[0]
    assert week["High"].iloc[0] == first["High"].max()
    assert week["Volume"].iloc[0] == first["Volume"].sum()
    assert all(d.weekday() == 4 for d in week.index)
    assert series.resample(daily, "M").index[0] == pd.Timestamp("2024-01-31")


def test_payload_has_benchmark_rs_and_flags_large_moves():
    daily = _daily(120)
    daily.iloc[60:, :4] *= 0.5                       # a 50% one-day drop
    bench = daily["Close"] * 0 + 200.0
    p = series.build_payload("ABC", daily, bench, "Nifty 200", "D", name="ABC LTD")
    assert p["benchmark"]["name"] == "Nifty 200" and len(p["benchmark"]["rs"]) == 120
    assert [m["date"] for m in p["largeMoves"]] == [str(daily.index[60].date())]
    assert series.build_payload("ABC", None, bench, "Nifty 200") is None
    json.dumps(p, allow_nan=False)                    # valid JSON: no NaN


# ── Store ────────────────────────────────────────────────────────────────────

def test_universe_takes_the_most_traded_at_review_months_only():
    days = pd.to_datetime(["2024-03-29", "2024-04-30"])
    panel = pd.DataFrame({"date": np.repeat(days, 3), "symbol": ["A", "B", "C"] * 2,
                          "value": [3, 2, 1, 1, 2, 9]})
    s = SETTINGS.model_copy(update={"universe": SETTINGS.universe.model_copy(
        update={"top_traded": 2, "window_months": 1, "review_months": [3]})})
    assert store.select_universe(panel, s) == {"A", "B"}      # April (C first) is not a review month


def test_held_symbols_come_from_ledger_fills(tmp_path):
    (tmp_path / "acc").mkdir()
    (tmp_path / "acc" / "ledger.json").write_text(json.dumps({"fills": [{"asset": "TCS"}, {"asset": "INFY"}]}))
    (tmp_path / "bad").mkdir()
    (tmp_path / "bad" / "ledger.json").write_text("not json")
    assert store.held_symbols(tmp_path) == {"TCS", "INFY"}
    assert store.held_symbols(tmp_path / "none") == set()


def _engine_table():
    return pd.DataFrame({
        "date": pd.to_datetime(["2024-01-02", "2024-01-01", "2024-01-01"]), "symbol": ["B", "B", "A"],
        "open": [50.0, 50, 10], "high": [51.0, 51, 11], "low": [49.0, 49, 9], "close": [50.0, 50, 10],
        "volume": [100.0, 100, 7], "raw_close": [100.0, 100, 10], "factor": [0.5, 0.5, 1.0],
        "security": ["B LTD", "B LTD", "A LTD"]})


def test_bars_scale_volume_against_the_split_and_sort():
    bars = store.to_bars(_engine_table())
    assert list(bars.symbol) == ["A", "B", "B"] and bars.date.iloc[1] < bars.date.iloc[2]
    assert bars.volume.tolist() == [7.0, 200.0, 200.0]           # half price, double volume


def test_store_reads_one_share_and_reloads_after_a_rebuild(tmp_path):
    out = tmp_path / SETTINGS.folder
    out.mkdir()
    bars = store.to_bars(_engine_table())
    store.write(bars, out / "bars.parquet", 2)
    (out / "manifest.json").write_text(json.dumps(store.manifest_for(bars, {})))
    s = store.ChartStore(tmp_path, SETTINGS)
    assert set(s.symbols()) == {"A", "B"} and s.symbols()["B"]["name"] == "B LTD"
    frame = s.bars("B")
    assert len(frame) == 2 and list(frame.columns) == ["Open", "High", "Low", "Close", "Volume", "RawClose", "Factor"]
    assert s.bars("ZZZ") is None
    store.write(bars[bars.symbol == "A"], out / "bars.parquet", 2)
    (out / "manifest.json").write_text(json.dumps(store.manifest_for(bars[bars.symbol == "A"], {})))
    import os
    os.utime(out / "bars.parquet", (1, 1))                       # a different stamp
    assert set(s.symbols()) == {"A"} and s.bars("B") is None


# ── Benchmark ────────────────────────────────────────────────────────────────

def _candles(days_closes):
    return json.dumps({"status": "success", "data": {"candles": [
        [f"{d}T00:00:00+05:30", c, c, c, c, 0, 0] for d, c in days_closes]}}).encode()


def test_benchmark_fetches_then_merges_only_new_days(tmp_path):
    first = [("2024-01-01", 100), ("2024-01-02", 101)]
    calls = []
    refreshed = benchmark.refresh(tmp_path, SETTINGS, date(2024, 1, 2),
                                  lambda url: (calls.append(url), (200, _candles(first)))[1])
    assert refreshed["added"] == 2 and "NSE_INDEX%7CNifty%20200" in calls[0]
    more = first + [("2024-01-03", 102)]
    again = benchmark.refresh(tmp_path, SETTINGS, date(2024, 1, 3), lambda url: (200, _candles(more)))
    assert again["added"] == 1
    assert benchmark.load(tmp_path, SETTINGS)["close"].tolist() == [100, 101, 102]
    assert benchmark.refresh(tmp_path, SETTINGS, date(2024, 1, 3), lambda url: pytest.fail("no fetch"))["added"] == 0


def test_benchmark_refuses_an_overlap_that_disagrees(tmp_path):
    benchmark.refresh(tmp_path, SETTINGS, date(2024, 1, 2),
                      lambda url: (200, _candles([("2024-01-01", 100), ("2024-01-02", 101)])))
    revised = [("2024-01-01", 100), ("2024-01-02", 110), ("2024-01-03", 111)]
    with pytest.raises(DatasetError, match="overlap"):
        benchmark.refresh(tmp_path, SETTINGS, date(2024, 1, 3), lambda url: (200, _candles(revised)))
    assert len(benchmark.load(tmp_path, SETTINGS)) == 2                     # nothing merged
    with pytest.raises(DatasetError, match="HTTP 500"):
        benchmark.refresh(tmp_path / "x", SETTINGS, date(2024, 1, 3), lambda url: (500, b""))


# ── Watchlists ───────────────────────────────────────────────────────────────

def test_watchlists_keep_known_symbols_only():
    out = watchlists.validate({"lists": {" Mine ": ["tcs", {"symbol": "INFY"}, "TCS", "NOPE"]}}, {"TCS", "INFY"})
    assert out == {"lists": {"Mine": ["TCS", "INFY"]}}
    for bad in ([], {"lists": {}}, {"lists": {"": []}}, {"lists": {"a": "TCS"}}):
        with pytest.raises(ValueError):
            watchlists.validate(bad, {"TCS"})


def test_watchlists_load_falls_back_to_default(tmp_path):
    assert watchlists.load(tmp_path / "none.json") == watchlists.DEFAULT
    (tmp_path / "w.json").write_text("{broken")
    assert watchlists.load(tmp_path / "w.json") == watchlists.DEFAULT


# ── Web routes ───────────────────────────────────────────────────────────────

@pytest.fixture
def client(tmp_path, auth_service):
    out = tmp_path / SETTINGS.folder
    out.mkdir()
    table = pd.concat([_engine_table()] * 1).reset_index(drop=True)
    bars = store.to_bars(table)
    store.write(bars, out / "bars.parquet", 1000)
    (out / "manifest.json").write_text(json.dumps(store.manifest_for(bars, {})))
    client = TestClient(create_app(ROOT, data_dir=tmp_path, settings=SETTINGS, accounts_dir=tmp_path / "accounts",
                                   auth=auth_service, extra_hosts={"testserver"}))
    sign_in(client)
    return client


def test_routes_serve_the_page_and_the_data(client):
    v = client.get("/api/charts/version").json()
    assert v["shares"] == 2 and v["benchmark"] == "Nifty 200" and v["through"] == "2024-01-02"
    assert client.get("/api/charts/design").json() == json.loads(json.dumps(indicators.design_dict()))
    page = client.get("/charts/")
    assert page.status_code == 200 and "app.js?v=" in page.text
    assert page.headers["cache-control"] == "no-store" and page.headers["x-content-type-options"] == "nosniff"
    assert "How a paper becomes a trade" in client.get("/", follow_redirects=False).text
    b = client.get("/api/charts/bars/B?tf=D").json()
    assert b["symbol"] == "B" and b["name"] == "B LTD" and b["benchmark"] is None
    assert client.get("/api/charts/trades").json() == []


def test_routes_refuse_unknown_symbols_and_bad_input(client):
    assert client.get("/api/charts/bars/NOPE").status_code == 404
    assert client.get("/api/charts/bars/..%2F..%2Fconfig").status_code == 404
    assert client.get("/api/charts/bars/B?tf=X").status_code == 422
    assert client.get("/charts/../config/charts.json").status_code == 404
    assert client.put("/api/charts/watchlists", content=b"x" * 1_000_001).status_code == 413
    assert client.put("/api/charts/watchlists", content=b"{bad").status_code == 400


def test_search_ranks_symbol_then_name(client):
    assert [h["symbol"] for h in client.get("/api/charts/search?q=b").json()] == ["B"]
    assert [h["symbol"] for h in client.get("/api/charts/search?q=ltd").json()] == ["A", "B"]
    assert client.get("/api/charts/search?q=").json() == []


def test_watchlists_round_trip(client):
    saved = client.put("/api/charts/watchlists", json={"lists": {"Mine": ["a", "NOPE"]}})
    assert saved.json() == {"lists": {"Mine": ["A"]}}
    assert client.get("/api/charts/watchlists").json() == {"lists": {"Mine": ["A"]}}
