# src/quantforge/backtesting/paper_sources.py
"""
Where a paper account's trades come from: the backtest's own engines.

Adjusted prices are built once from the daily files on disk and cut off at the
day asked. So a replay tests that no later price is used by the portfolio, but
not that a corporate action notice was already published on that day.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from quantforge.backtesting import ranking, ranking_run
from quantforge.backtesting.contract import StrategyContract
from quantforge.backtesting.costs import load_cost_profile
from quantforge.backtesting.data import adjust, nse
from quantforge.backtesting.experiment import BacktestPaths, ExperimentConfig
from quantforge.backtesting.paper import PaperAccount, PaperError, Snapshot
from quantforge.backtesting.portfolio import simulate
from quantforge.backtesting.runner import simulate_contract

_NO_FILLS = ["date", "asset", "units", "price", "cost", "reason"]
_NO_HOLDINGS = ["asset", "units", "price", "value"]
_BEYOND = 15          # calendar days: far enough to include a later bar


def _settings(account: PaperAccount, experiment: dict, through: date) -> dict:
    return {**experiment, "experiment_id": account.account_id, "start": account.start,
            "end": through, "starting_capital": account.starting_capital,
            "cost_profile": account.cost_profile}


def _daily_dates(data_dir: Path) -> list[pd.Timestamp]:
    files = sorted((nse.root(data_dir) / "daily").glob("*.parquet"))
    if not files:
        raise PaperError("no daily price tables: run `data nse build` first")
    days = pd.concat([pd.read_parquet(f, columns=["date"]) for f in files]).date
    return sorted(pd.to_datetime(days.unique()))


class RankingSource:
    def __init__(
        self, account: PaperAccount, rules: ranking.RankingRules | ranking.MixRules, experiment: dict, *,
        paths: BacktestPaths, app_config: Path, through: date,
        progress: Callable[[str], None] = lambda m: None,
        last_day_of: Callable[[pd.Period], pd.Timestamp | None] | None = None,
    ) -> None:
        self.account, self.through = account, through
        self.config = ranking_run.RankingExperiment.model_validate(_settings(account, experiment, through))
        self.model = load_cost_profile(app_config, account.cost_profile)
        app = json.loads(app_config.read_text(encoding="utf-8"))
        self.dates = _daily_dates(paths.data_dir)
        if self.dates[-1] < pd.Timestamp(through):
            raise PaperError(f"prices end on {self.dates[-1].date()}: update the daily files first")
        try:
            self.prepared = ranking_run.prepare_any(
                rules, self.config, paths.data_dir, adjust.AdjustSettings(**app["nse_adjust"]), progress,
                last_day_of)
        except ranking_run.NoReview:
            self.prepared = None
        self.method = next(iter(self.prepared.targets)) if self.prepared else None

    def days(self, through: date) -> list[date]:
        return [d.date() for d in self.dates
                if pd.Timestamp(self.account.start) <= d <= pd.Timestamp(through)]

    def _waiting(self, through: date) -> Snapshot:
        index = pd.DatetimeIndex([pd.Timestamp(d) for d in self.days(through)], name="date")
        capital = self.account.starting_capital
        values = pd.DataFrame({"equity": capital, "cash": capital, "costs": 0.0}, index=index)
        return Snapshot(pd.DataFrame(columns=_NO_FILLS), values, pd.DataFrame(columns=_NO_HOLDINGS),
                        ["waiting in cash for the first review"])

    def _run(self, through: date, delisted_known: bool) -> Snapshot:
        if through > self.through:
            raise PaperError(f"prices were prepared only through {self.through}")
        end = pd.Timestamp(through)
        targets = {} if self.prepared is None else {
            d: w for d, w in self.prepared.targets[self.method].items() if d <= end}
        waiting = self._waiting(through)
        if not targets:
            return waiting
        prices = self.prepared.prices
        if not delisted_known:
            prices = prices[prices.date <= end]
        result = simulate(prices, targets, self.account.starting_capital, self.model, end,
                          self.config.whole_shares, delisted_known,
                          dividends=self.prepared.dividends, fill=self.config.fill)
        values = pd.DataFrame({"equity": result.equity, "cash": result.cash, "costs": result.costs})
        before = waiting.values[waiting.values.index < values.index[0]]
        notes = [f"{e.date.date()} {e.asset}: {e.event}"
                 for e in result.events.itertuples() if e.date == values.index[-1]]
        orders, decided = [], None
        if result.waiting:
            notes.append(f"{len(result.waiting)} orders wait for the next trading day's open")
            orders = [{"asset": asset, "target_value": round(float(value), 2)}
                      for asset, value in sorted(result.waiting.items())]
            decided = str(max(targets).date())
        return Snapshot(result.trades, pd.concat([before, values]), result.open_positions, notes,
                        waiting=orders, decided=decided)

    def __call__(self, through: date) -> Snapshot:
        """Only what was known on the day."""
        return self._run(through, delisted_known=False)

    def backtest(self, through: date) -> Snapshot:
        return self._run(through, delisted_known=True)


class ContractSource:
    def __init__(
        self, account: PaperAccount, contract: StrategyContract, experiment: dict, *,
        spec: dict, spec_status: str, repo_root: Path, paths: BacktestPaths, app_config: Path,
    ) -> None:
        if contract.bar == "1min":
            raise PaperError("intraday contracts cannot be paper traded yet")
        self.account, self.contract, self.experiment = account, contract, experiment
        self.keywords = dict(spec=spec, spec_status=spec_status, repo_root=repo_root,
                             paths=paths, app_config=app_config)
        self._index: dict[date, list[date]] = {}

    def _result(self, through: date, fill_last_bar: bool = True):
        config = ExperimentConfig.model_validate(_settings(self.account, self.experiment, through))
        return simulate_contract(self.contract, config, fill_last_bar=fill_last_bar, **self.keywords)

    def __call__(self, through: date) -> Snapshot:
        result = self._result(through)
        values = pd.DataFrame({"equity": result.equity, "cash": result.cash, "costs": result.costs})
        notes = []
        if values.index[-1].date() < through:
            notes.append(f"prices end on {values.index[-1].date()}")
        if (self.experiment.get("fill_mode") or self.contract.fill.mode) == "signal_close":
            notes.append("fills are at the close that gave the signal: optimistic")
        return Snapshot(result.trades, values, result.open_positions, notes)

    def days(self, through: date) -> list[date]:
        # the engine needs two bars, so the first day is recorded with the second
        return [d.date() for d in self._result(through).equity.index][1:]

    def backtest(self, through: date) -> Snapshot:
        """
        An ordinary backtest run a little further, cut off at `through`, so that
        its rule of not trading on its own last bar does not touch these days.
        """
        result = self._result(through + timedelta(days=_BEYOND), fill_last_bar=False)
        end = pd.Timestamp(through)
        if result.equity.index[-1] <= end:
            raise PaperError(f"no prices after {through} to check the last day against")
        day = result.equity.index[result.equity.index <= end][-1]
        values = pd.DataFrame({"equity": result.equity, "cash": result.cash, "costs": result.costs}).loc[:end]
        units, weights = result.units.loc[day], result.weights.loc[day]
        held = units[units != 0]
        worth = weights[held.index] * result.equity.loc[day]
        holdings = pd.DataFrame({"asset": held.index, "units": held.to_numpy(),
                                 "price": (worth / held).to_numpy(), "value": worth.to_numpy()})
        return Snapshot(result.trades[result.trades.date <= end], values, holdings)
