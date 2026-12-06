# Backtest Engine

Code: `src/quantforge/backtesting/engine.py`, `costs.py`. Built in M22; contract rules connected in M23 (`strategy.py`).

The engine turns target weights into trades and keeps the books. It holds no strategy rules: a `decide(view)` function returns the wanted weight per asset (`NaN` leaves a position alone). `ContractStrategy` builds `decide` from a contract. Running one is described in [Backtest runs](BACKTEST_RUNS.md).

## One bar

1. Cash earns or pays interest for the bar.
2. A held asset with no price is kept or sold.
3. `next_open` or `next_close`: the previous bar's order fills.
4. Positions are valued at the close, or at the last known price.
5. `decide` is asked for new targets; with `signal_close` they fill at this close.
6. The books are reconciled.

## Rules

| Subject | Behaviour |
|---|---|
| Look-ahead | `decide` is called with the bar number and account at that close. A test changes future prices and checks that nothing earlier changes |
| Order size | Weight × equity at the fill price, before that fill's costs |
| No price for an order | Rejected and recorded; not carried to the next bar |
| Last bar | Nothing new is ordered; open positions are listed at their last price |
| No borrowing in the contract | Buys shrink just enough to pay costs. Orders unaffordable even without costs stop the run: a priority rule is needed |
| Borrowing allowed | Negative cash pays the borrow rate |
| Missing interest rate | Stops the run; not taken as zero |
| Equity at or below zero | The run stops, `RUINED` |
| Accounting | Equity from profit and loss must equal cash plus positions to the cent (relative 1e-9 on very large accounts), or the run stops |

## From contract to orders (`strategy.py`)

| Subject | Behaviour |
|---|---|
| Position state | Read from the account, so a rejected or delayed order is never assumed filled. A rejected order is not retried unless its rule fires again |
| Entry | Only when not held, with signal, stop level and volatility all known |
| Exit | Exit rule, trailing stop or capital-at-risk stop. No re-entry on the same bar |
| Trailing stop | Close against the level fixed on the previous checked bar; only moves up; a missing level keeps it |
| Capital-at-risk stop | Price paid x (1 - risk / weight bought). Does not move when the position is resized. Checked on the close of each signal bar, filled like the paper's own exit. None if the position is no larger than the risk |
| Both stops hit | The higher one is named in the trade log |
| Emergency level (`touch_risk`) | Rests in the market from the bar after the purchase (same day for a purchase at the open). Sells at the open if it opens at or below the level (`emergency_stop_gap`), else at the level if the low touches it (`emergency_stop`). No new purchase on that bar. A bar without open or low is logged, not checked |
| Monthly contract on daily prices | Signals on month-end closes; fills on daily bars |
| Weights | Fixed, or (target / N) / volatility. N counts assets with a price that day where the contract says so |
| Exposure cap | All wanted weights scaled together; weight wanted and ordered is logged |
| Not supported, refused | Short positions; rebalancing more often than signals are checked; an exposure cap with positions left unchanged |

## The 2% default risk variant

```bash
quantforge backtest contract add-default-risk backtest_contracts/<base>.json
```

It writes `<base>_default_risk.json`: the base contract plus the capital-at-risk stop, marked `quantforge_added`. The user's rule (2026-12-03): a close below the 2% level sells; the 2.5% level sells on touch during the day; an exact touch of the 2% level does not sell. It pins the same approved base spec, takes both figures from `config/strategy.json`, and is refused where the paper has risk management of its own. No variant spec is created in the database (the review step cannot approve one). What happens when the close equals this stop is the user's choice (`contract decide`).

## The user's choices

Set in the experiment config; none has a default.

| Setting | Values |
|---|---|
| `held_without_price` | `hold`: keep it, valued at the last price, until a price returns. `close_at_last_price`: sell at the last known price, which a real trader may not have got |
| `stop_start` | Needed only with a trailing stop and a delayed fill. `signal_bar`: the stop is set on the signal day and can sell from the fill day. `fill_bar`: set on the day of the fill, can sell from the next |
| `cost_profile` | A named entry under `cost_profiles` in `config/backtest.json`, with `model`, `params` and `source`. **None is defined yet** |

Cost models: `none` (the paper's own, where it excludes costs), `percent` (`rate` of traded value), `per_share` (`per_share`, `minimum`, `sell_multiplier`).

With `hold` on data that has a long hole, the price move during the hole is unknown when prices are built from returns (see `BACKTEST_DATA.md`).

## Not in the engine yet

| Item | Milestone |
|---|---|
| Short positions (refused today) | M27 |
| Market impact, whole shares | M28 |
| Resting entry orders (the capital-at-risk emergency stop is the only resting stop so far) | M29 |

## Early check of Century (M23, not yet the M26 reproduction)

Base contract, 48 industries, 1926-07 to 2024-03, no costs, same-day close fills, `missing_bars=skip`, `held_without_price=hold`. Annualised on 252 days; Sharpe taken as mean / volatility.

| | Backtest | Paper |
|---|---|---|
| Compound annual return | 18.25% | 18.2% |
| Volatility | 12.71% | 12.6% |
| Sharpe | 1.38 | 1.39 |
| Maximum drawdown | 33.4% | 33% |

The other settings of `missing_bars` and `held_without_price` moved return by 0.01 points and drawdown by up to 0.3. Next-day close fills gave 16.7% return, 12.9% volatility, 1.26 and 30.9% drawdown, nearly the same for both `stop_start` settings. These figures came from a one-off script; the same base figures were later reproduced through the run command ([Backtest runs](BACKTEST_RUNS.md)). M26 records the reproduction.

## Frequency

The engine runs on whatever bars it is given. A monthly strategy run on daily prices decides only on month-end bars, so `next_close` means the next day. On monthly prices alone it would mean a month later.

## Check on real data (snapshot of 2026-12-03)

| Check | Result |
|---|---|
| US market bought once and held, 1926-07 to 2024-03 | Engine equity equals direct compounding of the returns; 9.64% a year, 17.12% volatility, 84.1% maximum drawdown |
| 48 industries rebalanced daily with borrowing and costs (a speed test, not a strategy) | 25,710 bars, 1.18 million trades, about 3 seconds; books reconciled on every bar |

## Paper accounts

Simulated accounts that follow either engine: see [the bot plan](../planning/PAPER_BOT_PLAN.md).

## Ranking strategies (changing stock list)

```bash
quantforge backtest rank check backtest_rankings/momentum30_rebuild.json --config backtest_experiments/momentum30_rebuild.json
quantforge backtest rank run   backtest_rankings/momentum30_rebuild.json --config backtest_experiments/momentum30_rebuild.json --costs <profile>
```

`rank freeze` (same file, config and costs, plus `--by`) is needed before a run may reach the final period. `check` shows what each review picks and computes no performance. `run` simulates each weighting with the chosen costs and with none, keeps to the testing protocol and logs the trial.

| Part | File |
|---|---|
| Rules (universe, eligibility, score, buffer, weights, review months) | `backtest_rankings/*.json` |
| Universe, scores, selection, weights | `backtesting/ranking.py` |
| Daily portfolio: whole shares, price-limit locks, demergers, delistings | `backtesting/portfolio.py` |
| Data loading, run folder, report | `backtesting/ranking_run.py` |

Limits: price only (no dividends); idle cash earns nothing; the rules file cites a spec but is not checked against it as a contract is; large price moves with no known cause in held shares are listed in the report, not repaired.

First check, 2026-12-05: 24 reviews, 504 shares ever among the 200 most traded, 132 to 179 eligible per review. In that set 364 moves over 20% have no known cause and 14 notices could not be read.
