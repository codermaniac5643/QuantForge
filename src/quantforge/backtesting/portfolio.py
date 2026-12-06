# src/quantforge/backtesting/portfolio.py
"""
Daily simulation of a share portfolio that moves to new target weights on review
dates. Trades fill at the day's close, sales before purchases, in whole shares.

  Locked at a price limit (high equals low, away from the last close): an order
      on the wrong side is not filled and is tried again the next day.
  A day without a price: the share is held at its last price and the order waits.
  Never priced again (delisted or merged): sold at the last traded price.
  Marked `break_after` (demerger or scheme next day): sold at that day's close.

Unfilled orders lapse at the next review. Idle cash earns nothing.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd

from quantforge.backtesting.costs import CostModel


@dataclass
class PortfolioResult:
    equity: pd.Series
    cash: pd.Series
    costs: pd.Series
    trades: pd.DataFrame
    events: pd.DataFrame
    open_positions: pd.DataFrame          # shares as traded, at their last price
    income: pd.DataFrame | None = None    # dividends received: date, asset, shares, amount, cash



@dataclass
class _Share:
    close: float = math.nan       # adjusted, last traded
    factor: float = 1.0           # adjusted price / price as traded
    units: float = 0.0            # adjusted units held


def _cost(model: CostModel, shares: float, price: float) -> float:
    return float(model.charge(np.array([shares]), np.array([price]))[0])


def simulate(
    prices: pd.DataFrame, targets: dict[pd.Timestamp, pd.Series], capital: float,
    model: CostModel, end: pd.Timestamp, whole_shares: bool = True, delisted_known: bool = True,
    dividends: pd.DataFrame | None = None,
) -> PortfolioResult:
    """
    `prices`: date, symbol, high, low, close, factor, break_after (adjusted rows).
    `delisted_known`: a backtest sees that a share is never priced again. Going
    day by day nobody can, so pass False: the order waits and is reported.
    """
    if not targets:
        raise ValueError("no review dates")
    start = min(targets)
    prices = prices.sort_values(["date", "symbol"], kind="stable")
    last_day = prices.groupby("symbol").date.max()
    days = pd.DatetimeIndex(sorted(prices.date[(prices.date >= start) & (prices.date <= end)].unique()))
    before = prices[prices.date < start].groupby("symbol").tail(1)
    book = {r.symbol: _Share(r.close, r.factor) for r in before.itertuples()}
    rows = {day: group for day, group in prices[prices.date.isin(days)].groupby("date", sort=True)}

    # a dividend is paid on its ex-date, or on the first day after it with prices
    due: dict[pd.Timestamp, list[tuple[str, float]]] = {}
    if dividends is not None and len(dividends):
        slot = days.searchsorted(pd.DatetimeIndex(dividends.ex_date))
        for position, row in zip(slot, dividends.itertuples()):
            if position < len(days):
                due.setdefault(days[position], []).append((row.symbol, float(row.amount)))
    paid = []

    cash = float(capital)
    wanted: dict[str, float] = {}               # symbol -> money it should be worth
    reasons: dict[str, str] = {}
    trades, events, curve = [], [], []

    def trade(day, symbol: str, shares: float, reason: str) -> None:
        nonlocal cash, day_costs
        share = book[symbol]
        price = share.close / share.factor
        cost = _cost(model, shares, price)
        cash -= shares * price + cost
        day_costs += cost
        share.units += shares / share.factor
        if abs(share.units) < 1e-9:
            share.units = 0.0
        trades.append({"date": day, "asset": symbol, "units": shares, "price": price,
                       "value": shares * price, "cost": cost, "reason": reason})

    for day in days:
        day_costs = 0.0
        for symbol, amount in due.get(day, []):
            held_before = book.get(symbol)
            if held_before is not None and held_before.units > 0:
                shares = held_before.units * held_before.factor
                cash += shares * amount
                paid.append({"date": day, "asset": symbol, "shares": shares, "amount": amount,
                             "cash": shares * amount})
        today = {r.symbol: r for r in rows[day].itertuples()}
        locked: dict[str, int] = {}             # +1 locked up (no buying), -1 locked down
        for symbol, r in today.items():
            share = book.setdefault(symbol, _Share())
            if r.high == r.low and not math.isnan(share.close) and r.close != share.close:
                locked[symbol] = 1 if r.close > share.close else -1
            share.close, share.factor = r.close, r.factor
        held = {s for s, share in book.items() if share.units > 0}
        if day in targets:
            equity = cash + sum(book[s].units * book[s].close for s in held)
            target = targets[day]
            wanted = {s: 0.0 for s in held}
            wanted.update({s: float(w) * equity for s, w in target.items()})
            reasons = {s: "review" for s in wanted}
        for symbol in held:
            if symbol in today and today[symbol].break_after:
                wanted[symbol], reasons[symbol] = 0.0, "demerger or scheme"

        buys = []
        for symbol in sorted(wanted):
            share = book.get(symbol)
            if share is None or math.isnan(share.close):
                continue
            gone = delisted_known and day > last_day[symbol]
            if symbol not in today and not (gone and share.units > 0):
                if not delisted_known:
                    events.append({"date": day, "asset": symbol, "event": "no price: order waiting"})
                continue
            price = share.close / share.factor
            gap = wanted[symbol] - share.units * share.close
            if gap < 0 or (wanted[symbol] == 0 and share.units > 0):
                if locked.get(symbol) == -1:
                    events.append({"date": day, "asset": symbol, "event": "sale locked at price limit"})
                    continue
                owned = share.units * share.factor
                if wanted[symbol] == 0:
                    shares = owned
                else:
                    shares = min(owned, math.floor(-gap / price) if whole_shares else -gap / price)
                if shares > 0:
                    trade(day, symbol, -shares, "no longer traded" if gone else reasons[symbol])
                del wanted[symbol]
            elif gap > 0:
                if locked.get(symbol) == 1:
                    events.append({"date": day, "asset": symbol, "event": "purchase locked at price limit"})
                    continue
                buys.append((symbol, gap, price))
            else:
                del wanted[symbol]

        if buys:
            rate = model.params.get("rate", 0.0)
            need = sum(gap * (1 + rate) for _, gap, _ in buys)
            scale = min(1.0, max(cash, 0.0) / need)
            for symbol, gap, price in buys:
                budget = min(gap * scale, max(cash, 0.0) / (1 + rate))
                shares = budget / (price * 1.0)
                if whole_shares:
                    shares = math.floor(shares + 1e-9)
                while shares > 0 and shares * price + _cost(model, shares, price) > cash + 1e-6:
                    shares = shares - 1 if whole_shares else shares * 0.999
                if shares > 0:
                    trade(day, symbol, shares, reasons[symbol])
                else:
                    events.append({"date": day, "asset": symbol, "event": "less than one share affordable"})
                del wanted[symbol]

        value = sum(share.units * share.close for share in book.values() if share.units > 0)
        curve.append((day, cash + value, cash, day_costs))

    frame = pd.DataFrame(curve, columns=["date", "equity", "cash", "costs"]).set_index("date")
    columns = ["date", "asset", "units", "price", "value", "cost", "reason"]
    held = [{"asset": s, "units": share.units * share.factor, "price": share.close / share.factor,
             "value": share.units * share.close}
            for s, share in sorted(book.items()) if share.units > 0]
    return PortfolioResult(
        frame.equity, frame.cash, frame.costs, pd.DataFrame(trades, columns=columns),
        pd.DataFrame(events, columns=["date", "asset", "event"]),
        pd.DataFrame(held, columns=["asset", "units", "price", "value"]),
        pd.DataFrame(paid, columns=["date", "asset", "shares", "amount", "cash"]))
