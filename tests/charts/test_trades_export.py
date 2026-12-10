"""Chart app milestones 3-4: paper fills -> trades, account summaries, printable export, their routes."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from click.testing import CliRunner
from fastapi.testclient import TestClient

from quantforge.charts import export, store, trades
from quantforge.charts.settings import load_chart_settings
from quantforge.web.server import create_app
from tests.conftest import sign_in

ROOT = Path(__file__).resolve().parents[2]
SETTINGS = load_chart_settings(ROOT / "config")


def _bars(n=300, start="2024-01-01", factor_until=None, low=90.0, high=120.0):
    """Daily chart bars. Before `factor_until` the factor is 0.5 (a 1:2 split happened that day)."""
    days = pd.bdate_range(start, periods=n)
    factor = np.where(days < pd.Timestamp(factor_until), 0.5, 1.0) if factor_until else np.ones(n)
    close = 100 + np.sin(np.arange(n) / 9) * 8
    return pd.DataFrame({"Open": close, "High": np.full(n, high), "Low": np.full(n, low), "Close": close,
                         "Volume": np.full(n, 5000.0), "RawClose": close / factor, "Factor": factor},
                        index=pd.DatetimeIndex(days, name="Date"))


def _fill(day, asset, units, price, cost=1.0, reason="review"):
    return {"date": day, "asset": asset, "units": units, "price": price, "cost": cost, "reason": reason}


def _ledger(fills, holdings=(), through="2024-06-28", values=None):
    return {"through": through, "fills": list(fills), "holdings": list(holdings), "notes": [],
            "values": values or [{"date": through, "equity": 0.0, "cash": 0.0, "costs": 0.0}]}


# ── Fills -> trades ──────────────────────────────────────────────────────────

def test_top_ups_and_trims_are_legs_of_one_trade_until_flat():
    bars = {"AAA": _bars()}
    ledger = _ledger([_fill("2024-01-02", "AAA", 10, 100), _fill("2024-02-01", "AAA", 10, 110),
                      _fill("2024-03-01", "AAA", -5, 120), _fill("2024-04-01", "AAA", -15, 115),
                      _fill("2024-05-01", "AAA", 4, 100)],
                     holdings=[{"asset": "AAA", "units": 4, "price": 105, "value": 420}])
    first, second = trades.build("acc", ledger, bars.get)
    assert first["id"] == "acc:AAA:2024-01-02" and not first["is_open"] and first["exit_date"] == "2024-04-01"
    assert first["qty_in"] == 20 and first["avg_in"] == 105 and first["avg_out"] == pytest.approx(116.25)
    assert first["realised_gross"] == pytest.approx(5 * 15 + 15 * 10)        # average cost 105
    assert first["charges"] == 4 and first["realised_net"] == pytest.approx(221)
    assert first["realised_pct"] == pytest.approx(225 / 2100 * 100)
    assert [m["side"] for m in first["markers"]] == ["buy", "buy", "sell", "sell"]
    assert second["is_open"] and second["unrealised"] == pytest.approx(420 - 400)
    assert second["exit_date"] is None and second["days_held"] == (pd.Timestamp("2024-06-28") - pd.Timestamp("2024-05-01")).days


def test_a_split_inside_a_trade_is_put_into_entry_terms():
    """Bought 10 at 100 before a 1:2 split, sold 20 at 55 after it: rupees 1,100 - 1,000 = 100."""
    bars = {"AAA": _bars(factor_until="2024-03-01", low=40, high=120)}
    ledger = _ledger([_fill("2024-01-02", "AAA", 10, 100, cost=0), _fill("2024-04-01", "AAA", -20, 55, cost=0)])
    (t,) = trades.build("acc", ledger, bars.get)
    assert not t["is_open"] and t["qty_in"] == 10 and t["qty_out"] == pytest.approx(10)
    assert t["avg_out"] == pytest.approx(110) and t["realised_gross"] == pytest.approx(100)
    assert [(m["qty"], m["price"]) for m in t["markers"]] == [(10, 100), (20, 55)]     # the real fills
    assert t["warnings"] == []          # adjusted fill prices sit inside their bars


def test_one_share_in_two_accounts_gives_two_trades(tmp_path):
    for name in ("mix", "momentum"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "ledger.json").write_text(json.dumps(_ledger([_fill("2024-01-02", "AAA", 5, 100)])))
        (tmp_path / name / "account.json").write_text(json.dumps({"account_id": f"paper_{name}"}))
    (tmp_path / "_replays").mkdir()                                         # skipped
    (tmp_path / "_replays" / "ledger.json").write_text(json.dumps(_ledger([_fill("2024-01-02", "AAA", 5, 100)])))
    got = trades.build_all(tmp_path, {"AAA": _bars()}.get)
    assert sorted(t["account"] for t in got) == ["paper_mix", "paper_momentum"]
    assert len({t["id"] for t in got}) == 2
    assert all("not in the account's holdings" in t["warnings"][0] for t in got)
    assert trades.build_all(tmp_path / "none", {}.get) == []


def test_warnings_for_odd_fills():
    bars = {"AAA": _bars(low=90, high=110)}
    got = trades.build("acc", _ledger([_fill("2024-01-02", "AAA", -3, 100), _fill("2024-01-06", "AAA", 3, 100),
                                       _fill("2024-01-08", "AAA", 3, 150)]), bars.get)
    text = " ".join(w for t in got for w in t["warnings"])
    assert "a sell with no position open" in text
    assert "2024-01-06: no price bar" in text                                # a Saturday
    assert "fill 150 is outside" in text
    (none,) = trades.build("acc", _ledger([_fill("2024-01-02", "ZZZ", 1, 10)]), {}.get)
    assert none["ticker"] is None and none["warnings"][0] == "no chart prices for ZZZ"


def test_summaries_show_final_capital_and_dividends(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "account.json").write_text(json.dumps({"account_id": "paper_a", "starting_capital": 1000}))
    fills = [_fill("2024-01-02", "AAA", 5, 100, cost=2)]                      # cash 1000 - 502 = 498
    (tmp_path / "a" / "ledger.json").write_text(json.dumps(_ledger(
        fills, values=[{"date": "2024-06-28", "equity": 1060, "cash": 510, "costs": 2}])))
    (summary,) = trades.summaries(tmp_path)
    assert summary == {"account": "paper_a", "through": "2024-06-28", "starting_capital": 1000,
                       "final_capital": 1060, "cash": 510, "dividends_and_other": 12}
    (tmp_path / "a" / "ledger.json").write_text(json.dumps(_ledger([], holdings=[
        {"asset": "AAA", "units": 5, "price": 1, "value": 5}, {"asset": "BBB", "units": 0, "price": 1, "value": 0}])))
    assert trades.held_now(tmp_path) == {"paper_a": ["AAA"]}


# ── Export ───────────────────────────────────────────────────────────────────

def _sources(trade_list=()):
    data = {"AAA": _bars(), "BBB": _bars(start="2024-02-01")}
    bench = data["AAA"]["Close"] * 10 + np.arange(len(data["AAA"]))
    return export.Sources(bars=data.get, benchmark=bench, benchmark_name="Nifty 200",
                          trades=list(trade_list), known=set(data))


def test_render_makes_a_pdf_and_an_image_with_arrows():
    t = trades.build("acc", _ledger([_fill("2024-03-01", "AAA", 5, 100), _fill("2024-05-01", "AAA", -5, 101)]),
                     _sources().bars)
    src = _sources(t)
    assert export.render(src, "AAA", fmt="pdf").startswith(b"%PDF")
    assert export.render(src, "AAA", fmt="png", tf="W", size="screen", dpi=50).startswith(b"\x89PNG")
    with pytest.raises(LookupError):
        export.render(src, "NOPE")
    with pytest.raises(ValueError):
        export.render(src, "AAA", start="not a date")
    with pytest.raises(ValueError):
        export.parse_size("999x1")
    assert export.window_start(src, "AAA", "trade", 1) == "2024-02-01"
    assert export.window_start(src, "BBB", "trade", 1) is None


def test_snap_matches_the_screen_rule():
    index = pd.DatetimeIndex(["2024-01-05", "2024-01-12"])
    assert export._snap("2024-01-08", index, "D") == pd.Timestamp("2024-01-05")
    assert export._snap("2024-01-08", index, "W") == pd.Timestamp("2024-01-12")
    assert export._snap("2024-01-01", index, "D") is None


def test_bulk_reports_failures_and_saves_only_into_the_folder(tmp_path):
    data, name, mime, report = export.bulk(_sources(), ["AAA", "NOPE"], fmt="jpg", dpi=40)
    assert mime == "application/zip" and report["saved"] == ["AAA"] and report["failed"][0]["symbol"] == "NOPE"
    assert zipfile.ZipFile(io.BytesIO(data)).namelist() == ["AAA_chart.jpg"]
    assert export.save_bulk(data, name, tmp_path / "out") == ["AAA_chart.jpg"]
    evil = io.BytesIO()
    with zipfile.ZipFile(evil, "w") as z:
        z.writestr("../../escape.jpg", b"x")
    assert export.save_bulk(evil.getvalue(), "x.zip", tmp_path / "out") == ["escape.jpg"]
    assert not (tmp_path / "escape.jpg").exists()
    pdf, pdf_name, _, _ = export.bulk(_sources(), ["AAA", "BBB"], fmt="pdf", combine_pdf=True)
    assert pdf.startswith(b"%PDF") and pdf_name.endswith(".pdf")
    with pytest.raises(ValueError):
        export.bulk(_sources(), [])
    with pytest.raises(LookupError):
        export.bulk(_sources(), ["NOPE"])


def test_batch_exports_traded_or_open_shares(tmp_path):
    t = trades.build("acc", _ledger([_fill("2024-03-01", "AAA", 5, 100), _fill("2024-05-01", "AAA", -5, 101),
                                     _fill("2024-03-01", "BBB", 5, 100)],
                                    holdings=[{"asset": "BBB", "units": 5, "price": 100, "value": 500}]),
                     _sources().bars)
    everything = export.batch(_sources(t), tmp_path, fmt="png")
    assert everything["saved"] == ["AAA_chart.png", "BBB_chart.png"]
    assert export.batch(_sources(t), tmp_path, scope="open", fmt="png")["saved"] == ["BBB_chart.png"]


# ── Routes ───────────────────────────────────────────────────────────────────

def _engine_rows(symbol, bars):
    return pd.DataFrame({"date": bars.index, "symbol": symbol, "open": bars.Open, "high": bars.High,
                         "low": bars.Low, "close": bars.Close, "volume": bars.Volume, "raw_close": bars.RawClose,
                         "factor": bars.Factor, "security": f"{symbol} LTD"})


@pytest.fixture
def client(tmp_path, auth_service):
    out = tmp_path / "data" / SETTINGS.folder
    out.mkdir(parents=True)
    bars = store.to_bars(pd.concat([_engine_rows("AAA", _bars()), _engine_rows("BBB", _bars())]))
    store.write(bars, out / "bars.parquet", 1000)
    (out / "manifest.json").write_text(json.dumps(store.manifest_for(bars, {"built_at": "x"})))
    accounts = tmp_path / "accounts"
    (accounts / "mix").mkdir(parents=True)
    (accounts / "mix" / "account.json").write_text(json.dumps({"account_id": "paper_mix", "starting_capital": 1000}))
    (accounts / "mix" / "ledger.json").write_text(json.dumps(_ledger(
        [_fill("2024-03-01", "AAA", 5, 100), _fill("2024-05-01", "AAA", -5, 101), _fill("2024-03-01", "BBB", 2, 100)],
        holdings=[{"asset": "BBB", "units": 2, "price": 100, "value": 200}],
        values=[{"date": "2024-06-28", "equity": 1003, "cash": 803, "costs": 3}])))
    app = create_app(ROOT, data_dir=tmp_path / "data", settings=SETTINGS, accounts_dir=accounts,
                     outputs_dir=tmp_path / "outputs", auth=auth_service, extra_hosts={"testserver"})
    client = TestClient(app)
    sign_in(client)
    client.tmp = tmp_path
    return client


def test_trades_and_accounts_routes(client):
    got = client.get("/api/charts/trades").json()
    assert {t["id"] for t in got} == {"paper_mix:AAA:2024-03-01", "paper_mix:BBB:2024-03-01"}
    assert [t["symbol"] for t in client.get("/api/charts/trades?status=open").json()] == ["BBB"]
    assert client.get("/api/charts/trades?account=other").json() == []
    assert client.get("/api/charts/trades?status=bad").status_code == 422
    accounts = client.get("/api/charts/accounts").json()
    assert accounts["held"] == {"paper_mix": ["BBB"]}
    assert accounts["accounts"][0]["final_capital"] == 1003
    assert client.get("/api/charts/bars/AAA").json()["market"] == "stocks"


def test_trades_refresh_when_a_ledger_changes(client):
    assert len(client.get("/api/charts/trades").json()) == 2
    ledger = client.tmp / "accounts" / "mix" / "ledger.json"
    ledger.write_text(json.dumps(_ledger([_fill("2024-03-01", "AAA", 5, 100)])))
    import os
    os.utime(ledger, (2, 2))
    assert len(client.get("/api/charts/trades").json()) == 1


def test_export_routes(client):
    one = client.get("/api/charts/export/AAA?fmt=pdf&start=2024-02-01")
    assert one.status_code == 200 and one.content.startswith(b"%PDF")
    assert one.headers["content-disposition"].startswith("inline")
    assert client.get("/api/charts/export/AAA?download=true&fmt=png").headers["content-disposition"].startswith("attachment")
    assert client.get("/api/charts/export/NOPE").status_code == 404
    assert client.get("/api/charts/export/AAA?fmt=exe").status_code == 422
    assert client.get("/api/charts/export/AAA?start=nonsense").status_code == 400
    bulk = client.post("/api/charts/export/bulk", json={"symbols": ["aaa", "NOPE"], "fmt": "jpg"})
    assert bulk.status_code == 200 and json.loads(bulk.headers["x-export-report"])["saved"] == 1
    saved = client.post("/api/charts/export/bulk?save=true", json={"symbols": ["AAA", "BBB"], "fmt": "png"}).json()
    assert sorted(saved["files"]) == ["AAA_chart.png", "BBB_chart.png"]
    assert sorted(p.name for p in (client.tmp / "outputs").iterdir()) == ["AAA_chart.png", "BBB_chart.png"]
    for bad in (b"{bad", b"[]", json.dumps({"symbols": "AAA"}).encode(), json.dumps({"symbols": []}).encode()):
        assert client.post("/api/charts/export/bulk", content=bad).status_code == 400


def test_cli_lists_the_chart_commands():
    from quantforge.cli.main import cli

    result = CliRunner().invoke(cli, ["charts", "--help"])
    assert result.exit_code == 0 and "build" in result.output and "export" in result.output
    assert "--accounts-dir" in CliRunner().invoke(cli, ["serve", "--help"]).output
