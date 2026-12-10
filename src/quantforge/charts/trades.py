# src/quantforge/charts/trades.py
"""
Paper fills -> trades for the chart page. Read only: ledgers are never written here.

A trade is one account's holding of one share, from the buy that opens the position until
the position is back to zero. Top-ups and trims inside it are legs of the same trade.

Units and prices across corporate actions. A fill is recorded at the real (raw) price and
share count of its day. The engine rescales a holding's units when a split or bonus happens,
so the buy and the sell of one trade can be in different terms. Every leg is therefore put
into the terms of the trade's first day, using the chart store's adjustment factor:

    price_entry_terms = price * factor(day) / factor(first day)
    units_entry_terms = units * factor(first day) / factor(day)

Rupee amounts (units x price) do not change. A trade with no corporate action inside it
shows exactly the ledger's prices and units. Arrows show the real fill price and shares.

P&L uses average cost: a sell realises (sell price - average cost) on the units sold.
Charges are the ledger's per-fill costs; net = gross - every charge of the trade.
Unrealised P&L of an open trade uses the account's own holding value (as of its ledger date).
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pandas as pd

QTY_TOL = 1e-6            # relative: a position this close to zero is closed
PRICE_TOL = 0.02          # a fill may sit this far outside its bar's low-high before we warn

Bars = Callable[[str], "pd.DataFrame | None"]     # symbol -> chart bars (Low, High, Factor), or None


def accounts(accounts_dir: Path) -> list[tuple[str, dict]]:
    """(account id, ledger) for every account folder; folders starting with '_' are skipped."""
    found = []
    if not accounts_dir.is_dir():
        return found
    for folder in sorted(p for p in accounts_dir.iterdir() if p.is_dir() and not p.name.startswith("_")):
        try:
            ledger = json.loads((folder / "ledger.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        try:
            account_id = str(json.loads((folder / "account.json").read_text(encoding="utf-8"))["account_id"])
        except (OSError, ValueError, KeyError, TypeError):
            account_id = folder.name
        found.append((account_id, ledger))
    return found


def stamp(accounts_dir: Path) -> tuple:
    """Changes whenever any ledger changes: the server rebuilds trades only then."""
    if not accounts_dir.is_dir():
        return ()
    return tuple(sorted((str(p), p.stat().st_mtime) for p in accounts_dir.glob("*/ledger.json")))


def _factor_on(bars: pd.DataFrame | None, day: pd.Timestamp) -> tuple[float, bool]:
    """The adjustment factor of `day` (or of the last bar before it). Second item: the day is a bar."""
    if bars is None or bars.empty or "Factor" not in bars:
        return 1.0, False
    i = bars.index.searchsorted(day, side="right") - 1
    if i < 0:
        return 1.0, False
    value = float(bars["Factor"].iloc[i])
    return (value if value > 0 else 1.0), bars.index[i] == day


def _new(account: str, asset: str, has_bars: bool) -> dict:
    return {"account": account, "asset": asset, "legs": [], "warnings": [] if has_bars else
            [f"no chart prices for {asset}"], "units": 0.0, "peak": 0.0, "basis": 0.0, "realised": 0.0,
            "sold_cost": 0.0, "f0": None}


def _finish(t: dict, holding: dict | None, through: str | None, has_bars: bool) -> dict:
    legs = t["legs"]
    buys = [l for l in legs if l["side"] == "buy"]
    sells = [l for l in legs if l["side"] == "sell"]
    qty_in, qty_out = sum(l["qty_e"] for l in buys), sum(l["qty_e"] for l in sells)
    wavg = lambda ls: (sum(l["qty_e"] * l["price_e"] for l in ls) / sum(l["qty_e"] for l in ls)) if ls else None
    is_open = t["units"] > QTY_TOL * max(1.0, t["peak"])
    charges = sum(l["charges"] for l in legs)
    unrealised, warns = 0.0, list(t["warnings"])
    if is_open:
        if holding is not None:
            unrealised = float(holding["value"]) - t["basis"]
        else:
            warns.append("open in the trades but not in the account's holdings: unrealised P&L not shown")
    first, last = legs[0]["date"], legs[-1]["date"]
    end = (through or last) if is_open else last
    return {
        "id": f"{t['account']}:{t['asset']}:{first}", "market": "stocks", "symbol": t["asset"],
        "ticker": t["asset"] if has_bars else None, "setup": t["account"], "account": t["account"],
        "direction": "long", "is_open": is_open, "is_fut": False,
        "entry_date": first, "exit_date": None if is_open else last, "first_date": first, "last_date": last,
        "days_held": int((pd.Timestamp(end) - pd.Timestamp(first)).days),
        "avg_in": wavg(buys), "avg_out": wavg(sells), "qty_in": qty_in, "qty_out": qty_out,
        "open_qty": t["units"] if is_open else 0.0,
        "realised_gross": t["realised"], "charges": charges, "realised_net": t["realised"] - charges,
        "realised_pct": (t["realised"] / t["sold_cost"] * 100) if t["sold_cost"] else None,
        "unrealised": unrealised, "r_multiple": None, "data_end": through,
        "exit_reason": sells[-1]["reason"] if sells and not is_open else None,
        "markers": [{"side": l["side"], "date": l["date"], "qty": l["qty"], "price": l["price"],
                     "reason": l["reason"]} for l in legs],
        "warnings": warns,
    }


def build(account: str, ledger: dict, bars_of: Bars) -> list[dict]:
    """Trades of one account's ledger, oldest first."""
    fills = sorted((f for f in ledger.get("fills", []) if isinstance(f, dict)),
                   key=lambda f: (str(f.get("date")), str(f.get("asset"))))
    holdings = {str(h["asset"]): h for h in ledger.get("holdings", []) if isinstance(h, dict) and "asset" in h}
    through = ledger.get("through")
    by_asset: dict[str, list[dict]] = {}
    for f in fills:
        by_asset.setdefault(str(f["asset"]), []).append(f)
    out = []
    for asset, rows in by_asset.items():
        bars = bars_of(asset)
        has_bars = bars is not None and not bars.empty
        t = None
        for f in rows:
            day, units, price = pd.Timestamp(f["date"]), float(f["units"]), float(f["price"])
            if units == 0:
                continue
            factor, on_bar = _factor_on(bars, day)
            if t is None:
                t = _new(account, asset, has_bars)
                t["f0"] = factor
                if units < 0:
                    t["warnings"].append(f"{f['date']}: a sell with no position open")
            ratio = factor / t["f0"]
            qty_e, price_e = abs(units) / ratio, price * ratio
            if has_bars:
                if not on_bar:
                    t["warnings"].append(f"{f['date']}: no price bar that day")
                else:
                    row = bars.loc[day]
                    adjusted = price * factor
                    if not row["Low"] * (1 - PRICE_TOL) <= adjusted <= row["High"] * (1 + PRICE_TOL):
                        t["warnings"].append(f"{f['date']}: fill {price:g} is outside that day's range "
                                             f"(adjusted {adjusted:.2f} vs {row['Low']:.2f}-{row['High']:.2f})")
            side = "buy" if units > 0 else "sell"
            if side == "buy":
                t["basis"] += qty_e * price_e
                t["units"] += qty_e
                t["peak"] = max(t["peak"], t["units"])
            else:
                if qty_e > t["units"] * (1 + QTY_TOL) + QTY_TOL:
                    t["warnings"].append(f"{f['date']}: sold more than was held")
                sold = min(qty_e, t["units"])
                average = t["basis"] / t["units"] if t["units"] > 0 else price_e
                t["realised"] += sold * (price_e - average)
                t["sold_cost"] += sold * average
                t["basis"] -= sold * average
                t["units"] -= sold
            t["legs"].append({"side": side, "date": str(f["date"])[:10], "qty": abs(units), "price": price,
                              "qty_e": qty_e, "price_e": price_e, "charges": float(f.get("cost") or 0.0),
                              "reason": str(f.get("reason") or "")})
            if t["units"] <= QTY_TOL * max(1.0, t["peak"]):
                out.append(_finish(t, None, through, has_bars))
                t = None
        if t is not None:
            out.append(_finish(t, holdings.get(asset), through, has_bars))
    return sorted(out, key=lambda x: (x["first_date"], x["symbol"]))


def build_all(accounts_dir: Path, bars_of: Bars) -> list[dict]:
    """Every account's trades, newest activity first (the page's order)."""
    out = []
    for account, ledger in accounts(accounts_dir):
        out.extend(build(account, ledger, bars_of))
    return sorted(out, key=lambda t: (t["last_date"], t["id"]), reverse=True)


def held_now(accounts_dir: Path) -> dict[str, list[str]]:
    """{account: [symbols it holds as of its ledger date]}."""
    return {account: sorted(str(h["asset"]) for h in ledger.get("holdings", [])
                            if isinstance(h, dict) and float(h.get("units") or 0) > 0)
            for account, ledger in accounts(accounts_dir)}


def summaries(accounts_dir: Path) -> list[dict]:
    """Per account: starting and final capital (as of its ledger date), and what is not trade P&L.

    `dividends_and_other` = cash - (starting capital + every fill's cash flow). The ledger credits
    dividends to cash without a per-share record, so trade P&L leaves them out; this shows them."""
    out = []
    if not accounts_dir.is_dir():
        return out
    for folder in sorted(p for p in accounts_dir.iterdir() if p.is_dir() and not p.name.startswith("_")):
        try:
            account = json.loads((folder / "account.json").read_text(encoding="utf-8"))
            ledger = json.loads((folder / "ledger.json").read_text(encoding="utf-8"))
            capital = float(account["starting_capital"])
        except (OSError, ValueError, KeyError, TypeError):
            continue
        last = ledger["values"][-1] if ledger.get("values") else None
        flows = sum(-float(f["units"]) * float(f["price"]) - float(f.get("cost") or 0) for f in ledger.get("fills", []))
        out.append({
            "account": str(account.get("account_id", folder.name)), "through": ledger.get("through"),
            "starting_capital": capital, "final_capital": float(last["equity"]) if last else capital,
            "cash": float(last["cash"]) if last else capital,
            "dividends_and_other": round(float(last["cash"]) - capital - flows, 2) if last else 0.0,
        })
    return out
