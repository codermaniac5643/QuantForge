# src/quantforge/backtesting/engine.py
"""
Engine core (Milestone 22): walks the bars, turns target weights into trades,
and keeps the books. It knows nothing about any strategy: a `decide` function
says what weights are wanted, and the engine decides when and at what price
that happens.

Order of events on bar t:
    1. cash earns or pays interest for the bar
    2. a held asset with no price is kept or sold (the experiment says which)
    3. resting stops: sold at the open if it opens at or below the level,
       else at the level if the day's low touches it
       next_open:  the order from bar t-1 fills at today's open (after the
       open's stop sales, before the day's low)
       next_close: the order from bar t-1 fills at today's close
    4. positions are valued at today's close
    5. decide(view) is asked for new targets
       signal_close: they fill at this close
    6. the books are reconciled

An order for an asset with no price is rejected, not carried forward. Nothing is
ordered on the last bar. Short positions are not supported yet.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from quantforge.backtesting.capabilities import PRICE_EQUAL
from quantforge.backtesting.costs import CostModel

FILL_MODES = ("signal_close", "next_open", "next_close")
HELD_WITHOUT_PRICE = ("hold", "close_at_last_price")

_DUST = 1e-9          # relative to equity: smaller amounts are rounding, not trades
_CENT = 0.01
_BISECTIONS = 60


class EngineError(RuntimeError):
    """The run cannot continue without inventing something."""


@dataclass(frozen=True)
class Market:
    """Prices by date and asset, and what cash earns. A missing price is NaN."""

    close: pd.DataFrame
    open: pd.DataFrame | None = None
    lend_rate: pd.Series | None = None    # decimal return per bar; None: idle cash earns nothing
    borrow_rate: pd.Series | None = None  # decimal cost per bar; None: no borrowing
    low: pd.DataFrame | None = None       # with open: needed for resting stops


@dataclass(frozen=True)
class View:
    """What a decision may know about the account at the close of bar `bar`."""

    bar: int
    date: pd.Timestamp
    equity: float
    cash: float
    units: np.ndarray
    weights: np.ndarray
    entry_price: np.ndarray      # price paid when the open position began; NaN if flat
    entry_weight: np.ndarray     # weight of equity bought at that moment; NaN if flat
    stopped: np.ndarray          # sold by a resting stop on this bar


@dataclass(frozen=True)
class Order:
    """Wanted weight of equity per asset. NaN leaves that position alone."""

    targets: np.ndarray
    reasons: Mapping[int, str] = field(default_factory=dict)  # asset number -> why


Decide = Callable[[View], "Order | None"]
# (price paid, weight bought) per asset -> resting sell level; NaN where none
RestingStop = Callable[[np.ndarray, np.ndarray], np.ndarray]


@dataclass(frozen=True)
class SimulationResult:
    status: str                  # "BACKTESTED" or "RUINED"
    equity: pd.Series
    cash: pd.Series
    interest: pd.Series
    costs: pd.Series
    units: pd.DataFrame
    weights: pd.DataFrame
    trades: pd.DataFrame         # see _TRADE_COLUMNS
    events: pd.DataFrame         # date, decided, asset, event, detail
    open_positions: pd.DataFrame  # asset, units, price, value, price_date


_TRADE_COLUMNS = ["date", "decided", "asset", "units", "units_after", "price", "value", "cost", "reason"]
_EVENT_COLUMNS = ["date", "decided", "asset", "event", "detail"]


def check_books(expected: float, actual: float, date: object) -> None:
    """Equity built from profit and loss must match cash plus positions."""
    if not abs(expected - actual) <= max(_CENT, _DUST * abs(actual)):
        raise EngineError(
            f"accounting check failed on {date}: profit and loss give {expected:.2f}, "
            f"cash plus positions give {actual:.2f}")


def _check_inputs(
    market: Market, fill_mode: str, capital: float, held_without_price: str, resting: bool,
) -> None:
    if fill_mode not in FILL_MODES:
        raise EngineError(f"fill mode must be one of {FILL_MODES}, got {fill_mode!r}")
    if held_without_price not in HELD_WITHOUT_PRICE:
        raise EngineError(f"held_without_price must be one of {HELD_WITHOUT_PRICE}")
    if not capital > 0:
        raise EngineError("starting capital must be positive")
    close = market.close
    if close.empty or not close.index.is_monotonic_increasing or close.index.has_duplicates:
        raise EngineError("prices need unique dates in order")
    if fill_mode == "next_open" and market.open is None:
        raise EngineError("next_open fills need open prices")
    if resting and (market.open is None or market.low is None):
        raise EngineError("stops that sell on touch need open and low prices")
    for name, frame in (("open", market.open), ("low", market.low)):
        if frame is not None and not (frame.index.equals(close.index) and frame.columns.equals(close.columns)):
            raise EngineError(f"{name} and close prices must have the same dates and assets")
    for name, frame in (("close", close), ("open", market.open), ("low", market.low)):
        if frame is None:
            continue
        values = frame.to_numpy(float)
        if np.isinf(values).any() or (values[~np.isnan(values)] <= 0).any():
            raise EngineError(f"{name} prices must be positive numbers or missing")


class _Account:
    def __init__(self, assets: list[str], capital: float, costs: CostModel, can_borrow: bool):
        self.assets = assets
        self.cost_model = costs
        self.can_borrow = can_borrow
        self.cash = float(capital)
        self.units = np.zeros(len(assets))
        self.last_price = np.full(len(assets), np.nan)
        self.last_date: list[object] = [None] * len(assets)
        self.entry_price = np.full(len(assets), np.nan)
        self.entry_weight = np.full(len(assets), np.nan)
        self.trades: list[tuple] = []
        self.events: list[tuple] = []

    def value(self, price: np.ndarray) -> float:
        """Cash plus positions, each at `price` or at its last known price."""
        mark = np.where(np.isnan(price), self.last_price, price)
        return self.cash + float(np.sum(self.units * np.where(self.units != 0, mark, 0.0)))

    def event(self, date, decided, asset: int, event: str, detail: str = "") -> None:
        self.events.append((date, decided, self.assets[asset], event, detail))

    def book(
        self, date, decided, delta: np.ndarray, price: np.ndarray,
        reasons: Mapping[int, str], equity: float,
    ) -> tuple[np.ndarray, np.ndarray]:
        """Apply signed unit changes at `price`. Returns (units traded, costs)."""
        costs = self.cost_model.charge(delta, price)
        value = delta * np.where(delta != 0, price, 0.0)
        self.cash -= float(value.sum() + costs.sum())
        opened = (self.units == 0) & (delta != 0)
        self.units = self.units + delta
        flat = self.units == 0
        self.entry_price = np.where(flat, np.nan, np.where(opened, price, self.entry_price))
        self.entry_weight = np.where(
            flat, np.nan, np.where(opened, value / equity, self.entry_weight))
        for i in np.flatnonzero(delta):
            self.trades.append((date, decided, self.assets[i], delta[i], self.units[i], price[i],
                                value[i], costs[i], reasons.get(int(i), "target")))
        return delta, costs

    def fill(self, date, decided, order: Order, price: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Trade toward the order's weights at `price`."""
        equity = self.value(price)
        targets = order.targets
        wanted = ~np.isnan(targets)
        priced = ~np.isnan(price)
        for i in np.flatnonzero(wanted & ~priced & ((targets != 0) | (self.units != 0))):
            self.event(date, decided, i, "rejected_no_price", f"wanted weight {targets[i]:.6f}")

        trade = wanted & priced
        goal = np.where(trade, targets * equity / np.where(priced, price, 1.0), self.units)
        delta = goal - self.units
        small = np.abs(delta * np.where(priced, price, 0.0)) <= _DUST * equity
        delta[small & ~(trade & (targets == 0))] = 0.0   # a full exit is never left as dust
        if not self.can_borrow:
            delta = self._fit_cash(date, decided, delta, price, equity)
        return self.book(date, decided, delta, price, order.reasons, equity)

    def _fit_cash(self, date, decided, delta: np.ndarray, price: np.ndarray, equity: float) -> np.ndarray:
        """
        Without borrowing, buys shrink just enough to pay the costs. Orders that
        cannot be paid for even without costs need a priority rule: stop.
        """
        value = delta * np.where(delta != 0, price, 0.0)
        floor = -_DUST * equity
        if self.cash - value.sum() < floor:
            raise EngineError(
                f"{date}: the orders cost more cash than the account holds and the contract "
                "allows no borrowing; a priority rule is needed")

        def left(factor: float) -> float:
            scaled = np.where(delta > 0, delta * factor, delta)
            return self.cash - float((scaled * np.where(scaled != 0, price, 0.0)).sum()
                                     + self.cost_model.charge(scaled, price).sum())

        if left(1.0) >= floor:
            return delta
        if not (delta > 0).any() or left(0.0) < floor:
            raise EngineError(f"{date}: costs exceed the cash available and nothing can be borrowed")
        low, high = 0.0, 1.0
        for _ in range(_BISECTIONS):
            middle = (low + high) / 2
            low, high = (middle, high) if left(middle) >= floor else (low, middle)
        for i in np.flatnonzero(delta > 0):
            self.event(date, decided, i, "reduced_to_fit_cash", f"bought {low:.6f} of the order")
        return np.where(delta > 0, delta * low, delta)


def _interest(account: _Account, market: Market, bar: int, date) -> float:
    """Interest on the cash held from the previous close to this bar."""
    cash = account.cash
    if cash == 0 or (cash < 0 and not account.can_borrow):  # only rounding can be negative here
        return 0.0
    series = market.lend_rate if cash > 0 else market.borrow_rate
    if series is None:
        return 0.0
    rate = series.get(date, np.nan)
    if pd.isna(rate):
        raise EngineError(f"no interest rate for {date}; it is not assumed to be zero")
    earned = cash * float(rate)
    account.cash += earned
    return earned


def _checked(order: Order | None, assets: int, date) -> Order | None:
    if order is None:
        return None
    targets = np.array(order.targets, dtype=float)
    if targets.shape != (assets,) or np.isinf(targets).any():
        raise EngineError(f"{date}: an order needs one finite weight or NaN per asset")
    if (targets[~np.isnan(targets)] < 0).any():
        raise EngineError(f"{date}: short positions are not supported yet")
    return Order(targets, dict(order.reasons))


def _stop_sales(
    account: _Account, date, level: np.ndarray, price: np.ndarray, fill: np.ndarray,
    skip: np.ndarray, reason: str,
) -> tuple[np.ndarray, tuple[np.ndarray, np.ndarray, np.ndarray] | None]:
    """Sell held assets whose `price` is at or below their level, at `fill`."""
    hit = (account.units > 0) & ~skip & (price <= level * (1 + PRICE_EQUAL))
    if not hit.any():
        return hit, None
    delta, charged = account.book(
        date, date, np.where(hit, -account.units, 0.0), fill,
        {int(i): reason for i in np.flatnonzero(hit)}, account.value(fill))
    return hit, (delta, fill, charged)


def _without(order: Order, account: _Account, date, decided, stopped: np.ndarray) -> Order:
    """A bar that stopped an asset out takes no new order for it."""
    dropped = stopped & (np.nan_to_num(order.targets) > 0)
    for i in np.flatnonzero(dropped):
        account.event(date, decided, i, "cancelled_by_stop", f"wanted weight {order.targets[i]:.6f}")
    return Order(np.where(stopped, np.nan, order.targets), order.reasons)


def simulate(
    market: Market, decide: Decide, *, fill_mode: str, costs: CostModel,
    starting_capital: float, held_without_price: str, resting_stop: RestingStop | None = None,
    fill_last_bar: bool = False,
) -> SimulationResult:
    """
    `fill_last_bar`: orders filled at the signal close are also filled on the last
    bar. A backtest leaves them out; a paper account is always on its last bar.
    """
    _check_inputs(market, fill_mode, starting_capital, held_without_price, resting_stop is not None)
    dates = market.close.index
    assets = [str(c) for c in market.close.columns]
    closes = market.close.to_numpy(float)
    opens = None if market.open is None else market.open.to_numpy(float)
    lows = None if resting_stop is None else market.low.to_numpy(float)

    account = _Account(assets, starting_capital, costs, market.borrow_rate is not None)
    rows: list[tuple[float, float, float, float]] = []
    unit_rows: list[np.ndarray] = []
    weight_rows: list[np.ndarray] = []
    pending: tuple[object, Order] | None = None
    equity = float(starting_capital)
    status = "BACKTESTED"

    for bar, date in enumerate(dates):
        close = closes[bar]
        priced = ~np.isnan(close)
        held_before = account.units.copy()
        mark_before = np.where(np.isnan(account.last_price), 0.0, account.last_price)
        fills: list[tuple[np.ndarray, np.ndarray, np.ndarray]] = []  # units, price, costs
        interest = _interest(account, market, bar, date) if bar else 0.0

        missing = (account.units != 0) & ~priced
        if missing.any():
            if held_without_price == "close_at_last_price":
                price = account.last_price.copy()
                delta, charged = account.book(
                    date, date, np.where(missing, -account.units, 0.0), price,
                    {int(i): "price_missing" for i in np.flatnonzero(missing)}, account.value(price))
                fills.append((delta, price, charged))
            else:
                for i in np.flatnonzero(missing):
                    account.event(date, date, i, "held_without_price",
                                  f"valued at the price of {account.last_date[i]}")

        stopped = np.zeros(len(assets), bool)
        if resting_stop is not None:
            open_, low = opens[bar], lows[bar]
            for n in np.flatnonzero((account.units > 0) & priced & (np.isnan(open_) | np.isnan(low))):
                account.event(date, date, n, "no_intraday_price", "stop not checked during this day")
            level = resting_stop(account.entry_price, account.entry_weight)
            hit, sale = _stop_sales(account, date, level, open_, open_,
                                    ~priced | np.isnan(low), "emergency_stop_gap")
            stopped |= hit
            fills += [sale] if sale else []

        broke_at_fill = False
        waiting, pending = pending, None

        def fill_waiting(price: np.ndarray) -> None:
            nonlocal broke_at_fill
            decided, order = waiting
            if account.value(price) > 0:
                delta, charged = account.fill(date, decided, _without(order, account, date, decided, stopped), price)
                fills.append((delta, price, charged))
            else:
                broke_at_fill = True        # nothing left to trade with, whatever the close does

        if waiting is not None and fill_mode == "next_open":
            fill_waiting(opens[bar])
        if resting_stop is not None:
            # positions held through the day, including any bought at today's open
            level = resting_stop(account.entry_price, account.entry_weight)
            hit, sale = _stop_sales(account, date, level, lows[bar], np.where(np.isnan(opens[bar]), np.nan, level),
                                    stopped | ~priced | np.isnan(opens[bar]), "emergency_stop")
            stopped |= hit
            fills += [sale] if sale else []
        if waiting is not None and fill_mode == "next_close":
            fill_waiting(close)

        account.last_price = np.where(priced, close, account.last_price)
        for i in np.flatnonzero(priced):
            account.last_date[i] = date
        marks = np.where(np.isnan(account.last_price), 0.0, account.last_price)

        value = account.value(close)
        if value > 0 and not broke_at_fill:
            view_units = account.units.copy()
            weights = view_units * marks / value
            view = View(bar, date, value, account.cash, view_units, weights,
                        account.entry_price.copy(), account.entry_weight.copy(), stopped.copy())
            order = _checked(decide(view), len(assets), date)
            if order is not None:
                if bar == len(dates) - 1 and not (fill_last_bar and fill_mode == "signal_close"):
                    current = np.where(np.isnan(order.targets), 0.0, order.targets)
                    for i in np.flatnonzero(~np.isnan(order.targets) & ((current != 0) | (account.units != 0))):
                        account.event(date, date, i, "rejected_end_of_data",
                                      f"wanted weight {order.targets[i]:.6f}")
                elif fill_mode == "signal_close":
                    delta, charged = account.fill(date, date, _without(order, account, date, date, stopped), close)
                    fills.append((delta, close, charged))
                else:
                    pending = (date, order)

        charged_total = float(sum(c.sum() for _, _, c in fills))
        expected = equity + interest + float(np.sum(held_before * (marks - mark_before))) - charged_total
        for delta, price, _ in fills:
            traded = delta != 0
            expected += float(np.sum(delta[traded] * (marks[traded] - price[traded])))
        equity = account.value(close)
        check_books(expected, equity, date)

        rows.append((equity, account.cash, interest, charged_total))
        unit_rows.append(account.units.copy())
        weight_rows.append(account.units * marks / equity if equity > 0 else np.zeros(len(assets)))
        if equity <= 0 or broke_at_fill:
            status = "RUINED"
            account.events.append((date, date, "", "ruined", f"equity {equity:.2f}"))
            break

    index = dates[: len(rows)]
    table = pd.DataFrame(rows, index=index, columns=["equity", "cash", "interest", "costs"])
    still_open = [(assets[i], account.units[i], account.last_price[i],
                   account.units[i] * account.last_price[i], account.last_date[i])
                  for i in np.flatnonzero(account.units)]
    return SimulationResult(
        status=status, equity=table["equity"], cash=table["cash"],
        interest=table["interest"], costs=table["costs"],
        units=pd.DataFrame(unit_rows, index=index, columns=assets),
        weights=pd.DataFrame(weight_rows, index=index, columns=assets),
        trades=pd.DataFrame(account.trades, columns=_TRADE_COLUMNS),
        events=pd.DataFrame(account.events, columns=_EVENT_COLUMNS),
        open_positions=pd.DataFrame(still_open, columns=["asset", "units", "price", "value", "price_date"]),
    )
