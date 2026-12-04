# QuantForge: Backtest Phase Plan and Roadmap

**Audience:** the project owner (to approve) and AI agents (to build from)
**Date:** 2026-12-03
**Status:** approved 2026-12-03, including the five suggested choices in section 8 and the third-contract test in M26. M19 and M21-M25 built; **M26 phase gate passed** (Century 2% variant not run: no daily lows); M20 built; Faber runs on ETFs (the user's choice, 2026-12-03).
**Inputs:** [docs/STRATEGY_EXTRACTION_STATUS.md](../STRATEGY_EXTRACTION_STATUS.md), the five reviews in [docs/reviews/](../reviews/), and [QuantForge_Backtesting_Prototype_Plan.md](QuantForge_Backtesting_Prototype_Plan.md), a reference only.

---

> **2026-12-04:** the Faber tactical allocation paper was removed from the project at the user's request (the paper is too old). Mentions of it below are history; its files, data and database rows are no longer here.

## 1. Goal

Run each approved strategy on historical data and show:

1. **That the engine is correct:** it reproduces a paper's own results when given the paper's data.
2. **What the strategy really earns:** after costs, with the default 2% stop, with realistic fills, and later on other markets.

The order matters. Until one paper is reproduced, a result on new data can't be trusted.

## 2. What this plan keeps from the reference, and what it changes

The reference plan's principles stay: no LLM inside the backtest; the strategy definition is separate from the engine and from the experiment settings; gaps are never filled silently; costs are always included; everything can be rerun.

| Reference plan says | This plan does instead | Why |
|---|---|---|
| Start with two made-up papers (moving average crossover, momentum rank) | Start with our five **approved** strategies | They are real and already reviewed, and they cover the same skills |
| The strategy JSON goes straight into the compiler | Add a **strategy contract** between the approved spec and the engine | Our specs are written rules in plain English (`"Buy when monthly price > 10-month SMA"`), not machine conditions. Something has to translate them, and that step must be checked |
| Default timing: signal at close, fill at next open | Timing comes from the paper; next-open fills run as a second test | Faber and Century fill at the signal day's close. Changing that silently would stop us reproducing them |
| No QuantForge sizing defaults | Same, with one allowed exception: the user's 2% stop, only as a separate `default_risk` variant | Already decided by the user |
| One results report | Report plus a **paper comparison** against `reported_results` | The approved specs already hold the paper's numbers |

## 3. Starting point

### 3.1 The five approved strategies

| Strategy | Data it needs | Can we get that data? | Order |
|---|---|---|---|
| **Century of industry trends** (daily breakout, long only) | 48 US industry daily returns and 1-month T-bill, 1926–2024 | **Yes, free:** Kenneth French Data Library, the same source the paper used | 2nd: the reproduction test |
| **Faber tactical allocation** (monthly, long or cash) | Monthly total returns for 5 asset classes and T-bills, 1973–2012 | Partly. Free total-return histories for all five are hard to find. ETFs exist only from about 2003–2006 | 1st: first end-to-end run |
| **Time series momentum** (monthly, long and short futures) | Daily prices for 58 futures with roll rules, 1965–2009 | Mostly paid | Later |
| **Trend following on stocks** (daily all-time-high breakout) | All US stocks including delisted ones, historical Russell 3000 membership, CPI | Paid (the paper used Norgate) | Later |
| **ORB stocks in play** (5-minute intraday breakout) | 5-minute bars for all US stocks including delisted ones, 2016–2023 | Paid | Last: needs an intraday engine |

**Faber first** because it is the simplest complete loop: monthly, five assets, one indicator. **Century second** because it is the only strategy whose exact data is free, so it is the real test of correctness. It is also a breakout system, which matches the user's own trading.

### 3.2 Decisions already made

These come from the reviews and the user. Each is recorded in the contract as a backtest choice and cited in every report.

| Strategy | Decision |
|---|---|
| All | 2% default stop: from the buy price, loss at most 2% of **total** capital, only when the paper has no risk management of its own. It is a separate variant, never the base. If a trailing stop also exists, the higher stop is in force |
| All | Any market may be tested later; market choice comes after the engine exists |
| Century | Compare next close with the stop fixed the day before; initial stop = lower band on the buy day; test signal-close and next-close fills; σ = 14-day standard deviation; N = assets with data that day; report with and without slippage; market hedge left out |
| Time series momentum | Size with σ(t−1); zero past return = flat; report gross exposure before any cap; costs per asset class, with and without; month-end and next-day fills; 2% stop entry price = start of the current long or short run |
| Trend following on stocks | Use `min(1, 2/W)` for the leverage cap (the paper prints `max`) |
| ORB | Relative volume uses the previous 14 days (the paper prints t−1 inside the sum) |
| Faber | Report with and without the 2% stop (10% below the buy price on a 20% position) |

## 4. Architecture

```
Approved spec (research_library, DB)          Market data store (local Parquet + manifest)
        │                                              │
        ▼                                              │
Strategy contract  ◄── decisions from reviews          │
(machine rules, each citing spec rule IDs)             │
        │                                              │
        ▼                                              │
Contract checker ── coverage, provenance, version pin  │
        │                                              │
        ▼                                              ▼
Compiler ── capabilities resolved, warmup, data needs ─► Data checker
        │
        ▼
Engine: indicators (vectorised) → signals → orders → fills → costs → portfolio → risk
        │
        ▼
Results: trades, daily equity, exposure, diagnostics
        │
        ▼
Metrics (paper's conventions) → Paper comparison → Bias checks → Report
```

No LLM call anywhere. Guards and checks are deterministic.

### 4.1 The strategy contract

One JSON file per strategy version and variant. It holds only what the engine needs, and **every element cites where it comes from**:

| Source tag | Meaning |
|---|---|
| `spec:<rule_id>` | An approved spec rule (`spec:entry_1`) |
| `decision:<review>#<n>` | A recorded backtest decision (`decision:century#1`) |
| `quantforge_added` | Only in variants (the 2% stop) |

Example (Faber, abridged):

```json
{
  "contract_version": 1,
  "strategy_id": "4a548239-6c40-4d16-ba56-3b701d63fabb",
  "spec_version": 2,
  "variant": "base",
  "bar": "1mo",
  "universe": {"assets": ["us_large_cap", "foreign_developed", "us_10y_bond", "commodities", "reits"], "source": "spec:universe_1"},
  "indicators": {"sma10": {"kind": "sma", "input": "close", "period": 10, "source": "spec:entry_1"}},
  "entry": {"when": {"gt": ["close", "sma10"]}, "source": "spec:entry_1"},
  "exit": {"when": {"lt": ["close", "sma10"]}, "source": "spec:exit_1"},
  "fill": {"at": "signal_close", "source": "spec:entry_2"},
  "sizing": {"kind": "fixed_weight", "weight": 0.20, "source": "spec:size_1"},
  "idle_cash": {"earns": "tbill_3m", "source": "spec:cash_1"},
  "rebalance": {"every": "month_end", "source": "spec:port_4"},
  "costs": {"model": "none", "source": "spec:cost_1"},
  "ties": {"close_equals_sma": "keep_current_state", "source": "decision:faber#1"}
}
```

The contract describes **what**; the experiment config (section 4.4) describes **where and when**: market, dates, data set, capital, costs to add, fill variants.

**The contract checker refuses to run when:**

- the spec it cites is not `approved`, or has been superseded (version pin);
- an element has no source, or `quantforge_added` appears in a base contract;
- an entry, exit, sizing or stop rule in the spec is neither used nor listed under `not_used` with a reason (coverage check);
- a parameter differs from the number in the cited spec rule.

### 4.2 Capabilities

A registry of indicators, conditions, sizing methods, stops and cost models. Each entry states its inputs, parameters, warmup and output, and has tests with hand-calculated values.

| Needed for | Capabilities |
|---|---|
| Faber | SMA, comparison, fixed weight, month-end schedule, cash interest |
| Century | EMA, Donchian high and low, adapted Keltner (1.4 × k × mean absolute change), min/max of bands, trailing stop that only rises, 14-day standard deviation, inverse-volatility weight, leverage cap scaling, daily rebalance |
| Time series momentum | N-month return and sign, EWMA volatility (centre of mass 60 days, ×261), volatility-scaled weight, long and short |
| Trend following on stocks | All-time high, ATR(42), ATH × (1 − ATR/close)^10 stop, annualised volatility(42), price and dollar-volume filters, CPI adjustment, per-share commission with minimum, I-Star market impact, borrowing spread |
| ORB | Intraday opening range, relative volume, stop-order entry, risk-based sizing (1% per trade), 4x leverage cap, end-of-day exit |
| 2% variant | Fixed stop from the buy price at 0.02 ÷ position weight |

A capability the contract asks for but the registry lacks gives state `REQUIRES_IMPLEMENTATION`. A strategy is never run with a substitute.

### 4.3 Engine

**Bar loop across dates, vector math across assets.** Indicators are computed for all dates at once. The loop then walks the dates, handling every asset in one array step. This handles stops and daily rebalancing correctly and stays fast enough for about 3,000 stocks × 9,000 days.

**Timing model**, enforced by the engine rather than each strategy:

| Fill mode | Signal uses | Fill price | Used by |
|---|---|---|---|
| `signal_close` | Close of day t | Close of day t | Faber and Century as published. Marked optimistic in reports |
| `next_open` | Close of day t | Open of day t+1 | Trend following on stocks |
| `next_close` | Close of day t | Close of day t+1 | Second test for Faber, Century and time series momentum |
| `intraday_stop` | Price crosses a resting order level | Order price, or the open if it gaps past | ORB (later milestone) |

The engine only shows a strategy data up to the decision time. A test feeds a future price spike and checks that it cannot change any earlier decision.

**Accounting check after every bar:** cash + value of positions = equity, to the cent. A broken check stops the run with an error, not a warning.

### 4.4 Data store and experiment config

- **Data:** local Parquet files under `market_data/` (git-ignored). Each data set has a manifest: source, download date, date range, SHA-256 of the file, and adjustment type (price, total return, excess return).
- **Experiment config:** contract path, data set IDs, dates, starting capital, currency, fill mode, cost profile (chosen by the user on every run, no default), risk-free series, metric conventions, engine version.
- **Reproducibility:** contract + data hashes + config + engine version give a run fingerprint. Running the same fingerprint twice must give identical files.

### 4.5 Results and storage

- Files in `backtest_results/<run_id>/` (git-ignored): `config.json`, `trades.parquet`, `equity.parquet`, `positions.parquet`, `diagnostics.parquet`, `report.md`.
- A new database table `backtest_runs`: run ID, strategy ID, variant, contract version, fingerprint, status, headline metrics, file path. Alembic migration. APPROVED specs are not changed.
- Contracts are QuantForge's own work, not paper text, so they live in git under `backtest_contracts/`.

### 4.6 Metrics and the paper comparison

Metric conventions differ by paper and must match the paper's for comparison:

| Paper | Convention to copy |
|---|---|
| Faber | "Return" = compound annual growth; volatility = annualised standard deviation of monthly returns; Sharpe subtracts the T-bill return of the same period (5.41% for 1973-2012; found in M24 that the p.34 label does not fit its own figures) |
| Century | IRR, volatility, Sharpe and maximum drawdown from daily returns, before costs |
| Others | Read from the review when that strategy is built |

The comparison table lists each `reported_result` beside the backtest value for the same period, with the difference and a pass or fail against the tolerance (section 8, decision 4).

Every report also shows: net and gross results; the number of trades; exposure over time; each assumption with its source; each bias check; and the trades affected by any special rule (gap fills, same-bar stops, rejected orders).

### 4.7 CLI

```
quantforge backtest data fetch|check <dataset>
quantforge backtest contract check <contract>
quantforge backtest run <contract> --config <experiment>
quantforge backtest report <run_id>
quantforge backtest compare <run_id>       # against the paper's reported results
```

## 5. Edge cases

Each row needs a test before its milestone is complete. "Fix" says what the engine does.

### 5.1 Data

| Case | Example in our strategies | Fix |
|---|---|---|
| Survivorship bias | Trend following on stocks, ORB | Only point-in-time universes count as faithful. Otherwise the run is labelled `SURVIVORSHIP_BIASED` in every report and cannot pass the paper comparison |
| Price return vs total return | Faber and Century use total returns | The manifest states the adjustment. The checker refuses a price-only set where the contract needs total return |
| Adjusted vs raw prices | "$10 minimum price", "$5 open", "$0.50 ATR", per-share commission | Filters and commissions use raw prices and share counts; signals use adjusted prices. Both must be loaded |
| Returns-only data | French industries have returns, no prices | Build a price index from returns, starting at 100. The paper did the same |
| All-time high depends on where data starts | Trend following on stocks | Warmup = full history from listing. If the data starts after the listing date, flag the stock |
| Assets start on different dates | Faber 13-asset version, Century ETF test, time series momentum | An asset joins on its first valid bar after warmup. N = assets available that day (decided) |
| Missing bars, stale prices, zero volume | Any | Forward-fill at most a configured number of bars and flag it. No trading on a filled bar |
| Zero or negative prices | Oil futures, April 2020 | Percentage-return formulas refuse to run. Futures use price-difference returns |
| Duplicate or unsorted dates, wrong timezone | Any | The data checker rejects the set |
| Different trading calendars | Faber's 5 asset classes, futures, other countries | Monthly strategies use each asset's last trading day of the month. Daily multi-asset strategies use the union calendar with no trading on an asset's holidays |
| Half-day sessions, daylight saving | ORB's 4:00 pm exit | Exchange calendar with early closes; times kept in exchange local time |
| Futures rolls | Time series momentum | Returns from the held contract with a stated roll rule; never a raw spliced price |
| Data revisions | French data is revised over time | The data hash is part of the run fingerprint; a revision gives a new fingerprint |
| Inflation-adjusted thresholds | "$1 million dollar volume, inflation-adjusted" | CPI series with its own manifest |
| Other currencies | Tests on Indian or other markets | Results in the experiment's currency, with FX conversion stated |

### 5.2 Signals and timing

| Case | Example | Fix |
|---|---|---|
| Look-ahead | Century's text puts day t+1's lower band in day t+1's stop; time series momentum's σ(t) vs σ(t−1) | Engine data-visibility rule plus the recorded decisions |
| Fill at the signal bar's close | Faber, Century | Allowed only as `signal_close`, labelled optimistic, always paired with a `next_close` run |
| Warmup | 10 months (Faber), 40 days (Century), 12 months plus EWMA settling (time series momentum) | No signal until every input is valid; the warmup is printed in the report |
| Exact tie | Close equals its average (Faber); past return exactly zero (time series momentum); first candle open equals close (ORB) | The user chooses the tie rule; nothing is defaulted. Without one: `REQUIRES_CLARIFICATION` |
| Ranking ties | Top 20 by relative volume (ORB); top 6 of 13 (Faber variation) | Stable tie-break by asset ID, recorded |
| Long-to-short flip on one bar | Time series momentum | One order for the net change; costs on the full traded amount |
| Re-entry the bar after a stop | Century, trend following on stocks | Allowed only when the entry rule fires again; no same-bar exit and re-entry unless the contract says so |
| Signal on the last bar | All | No new orders on the last bar; open positions valued at the last close and listed as open |

### 5.3 Fills, stops and orders

| Case | Example | Fix |
|---|---|---|
| Gap through the stop | Any stop | Fill at the open, not at the stop price |
| Stop and entry in the same intraday bar | ORB on 5-minute bars | Assume the stop was hit (conservative); count and report these trades |
| Stop checked on close vs intraday | Century and trend following on stocks check the close and act on the next bar; the 2% stop is not specified | 2% stop uses the same checking method as the paper's own exit (section 8, decision 3) |
| Trailing stop only rises | Century, trend following on stocks | Engine enforces stop(t) ≥ stop(t−1) and tests it |
| 2% stop combined with a trailing stop | Century, trend following on stocks | The higher stop is in force; the report says which one closed each trade |
| 2% stop when position weight changes | Century rebalances daily, Faber monthly | Stop price set once from the weight on the buy day (section 8, decision 3) |
| Order not fillable | Halted stock, limit-up or limit-down (common in India), no volume | Order rejected and recorded; retried on the next bar only if the contract says so |
| Partial fills | Small stocks at large capital | Capped at a share of the day's volume when a volume model is configured; recorded |

### 5.4 Sizing, portfolio and cash

| Case | Example | Fix |
|---|---|---|
| Volatility zero, missing or tiny | Inverse-volatility sizing (Century, time series momentum, trend following on stocks) | No position when volatility is missing or zero. Large weights are shown, not hidden; the cap applies only if the paper has one |
| Leverage cap | 200% (Century, trend following on stocks), 4x (ORB) | Scale all weights together; report exposure before and after the cap |
| Not enough cash for all signals | ORB with 20 candidates, trend following on stocks | Priority order taken from the paper; if none is stated: `REQUIRES_CLARIFICATION` |
| Whole shares vs fractions | Trend following on stocks says no fractional shares | Contract setting. Index and industry data trade fractions |
| Minimum lot sizes | Indian futures | Market profile setting |
| Cash interest and borrowing | Century (T-bill both ways), trend following on stocks (2× risk-free, at least 1% spread), Faber (broker call rate for leverage) | Daily accrual from a stated rate series |
| Short positions | Time series momentum, ORB | Borrowing cost and dividends owed on shorts in the cost profile; futures need no borrowing |
| Futures capital | Time series momentum is quoted on notional value | Futures returns are excess returns; collateral earns the risk-free rate only if the contract says so |
| Yearly capital reset | Trend following on stocks resets capital each January | Contract setting; reported per year |
| Equity at or below zero | Leverage | The run stops, marked `RUINED` |

### 5.5 Costs

| Case | Example | Fix |
|---|---|---|
| Per-share commission with minimum, extra on sells | Trend following on stocks, ORB | Cost model `per_share` with minimum and sell multiplier |
| Market impact | Trend following on stocks (I-Star with stated constants) | Cost model `istar`; needs average daily volume and volatility |
| Paper excludes costs | Faber, Century | The user names a cost profile on every run (decided 2026-12-03). Every report shows the paper's own cost assumption and that profile side by side |
| Market-specific costs | India: securities transaction tax, stamp duty, GST, exchange fees | One cost profile per market, versioned, with sources |
| Rebalancing costs | Daily rebalancing (Century) | Every rebalance trade is charged; a turnover threshold is a variant setting |

### 5.6 Metrics

| Case | Fix |
|---|---|
| Arithmetic vs compound return, IRR vs CAGR | Convention set per paper (section 4.6) |
| Fixed vs time-varying risk-free rate in Sharpe | Same |
| Period mismatch with the paper | The comparison uses exactly the paper's period, or is marked not comparable |
| Open positions at the end | Valued at the last close; listed separately |
| Few trades | Reports with fewer than 30 trades carry a warning |

## 6. Strategy states

From the reference plan, with two additions.

| State | Meaning | Can run? |
|---|---|---|
| `READY` | Contract checked, all capabilities exist, data present | Yes |
| `REQUIRES_IMPLEMENTATION` | A capability is missing | No |
| `REQUIRES_CLARIFICATION` | A tie rule, priority order or similar is undecided | No |
| `REQUIRES_DATA` (new) | The data set is missing or fails its checks | No |
| `INVALID` | Contract fails its checks | No |
| `BACKTESTED` / `FAILED` / `RUINED` (new) | Run outcome | — |

A run on data that is not faithful (survivorship-biased, or proxies for the paper's series) can be `BACKTESTED`, but the label appears on every page of its report.

## 7. Roadmap

Milestone numbers continue from the strategy phase (M12–M18). Each milestone ends with the full test suite passing and its docs updated.

| # | Milestone | Delivers | Done when |
|---|---|---|---|
| **M19** (built) | Contract and foundations | Contract schema, contract checker, experiment config, `backtest_runs` table and migration, results folder layout, CLI skeleton. Faber and Century contracts written | Both contracts pass the checker; changing a spec parameter or superseding the spec makes the checker fail |
| **M20** (built) | Data layer | Parquet store with manifests, data checker, exchange calendars and month-end helper. Loaders: French 48 industries and risk-free rate (daily), Faber data per decision 1 | Data checker catches each case in 5.1 that applies, using small test files |
| **M21** (built) | Capabilities for Faber and Century | Registry and the capabilities listed for them in 4.2 | Each matches hand-calculated values; warmup is correct |
| **M22** (built; [engine notes](../spec/BACKTEST_ENGINE.md). Resting-order gap fills moved to M29) | Engine core | Bar loop, timing modes (`signal_close`, `next_open`, `next_close`), orders, fills, cash accounting, cost models (none, percent, per-share), end-of-data handling | Synthetic tests with hand-calculated P&L pass; look-ahead test passes; the accounting check never breaks |
| **M23** (built) | Sizing, portfolio and risk | Fixed weight, inverse volatility, leverage cap, rebalancing, trailing stop, the 2% stop variant, rejected orders | All cases in 5.3 and 5.4 for these strategies are tested |
| **M24** (built; [run notes](../spec/BACKTEST_RUNS.md)) | Results, metrics and reports | Trade log, equity, diagnostics, metrics with paper conventions, paper comparison, bias checks, fingerprint | The same run twice gives identical files; metrics match hand calculations on a short series |
| **M25** (done on ETFs; [results](../spec/BACKTEST_RUNS.md)) | Faber end to end | Base run, `next_close` run, 2% stop variant run, cost-profile run | Report written; differences from the paper explained (proxy data, if used) |
| **M26** (gate passed; [results](../spec/BACKTEST_RUNS.md)) | **Century reproduction (phase gate)** | Base run on French data 1926–2024, then fill, cost and 2% variants | **Within tolerance of the paper's IRR 18.2%, volatility 12.6%, Sharpe 1.39 and drawdown 33%.** If not, find the cause before going further. **Also: a third, simple breakout contract must run with no engine code change** |
| M27 | Time series momentum | Futures returns, roll handling, long and short, EWMA volatility | Needs futures data (decision 1) |
| M28 | Trend following on stocks | Raw and adjusted prices, filters, I-Star, borrowing, yearly reset, whole shares | Needs a survivorship-free stock data set (decision 1) |
| M29 | Intraday engine and ORB | 5-minute bars, resting stop orders and their gap fills, same-bar rule, session calendar | Needs intraday data (decision 1) |
| M30 | Other markets | Market profiles: calendar, currency, costs, lot sizes, price limits. First non-US run | User chooses the market |

**Phase gate:** M26 passes. Until then, no result on other markets or new data is presented as meaningful.

**Not in this phase:** parameter optimisation, walk-forward testing, Monte Carlo, combining strategies, live data, paper or live trading, a dashboard. (Testing a paper's own published alternatives, such as Faber's 3–12 month averages, is allowed: those are its modifications, not optimisation.)

## 8. Decisions (suggested choices accepted 2026-12-03)

| # | Decision | Suggested choice | Needed before |
|---|---|---|---|
| 1 | **Data sources and budget** | Free sources first: Kenneth French for Century; for Faber, the closest free total-return series, with ETFs (from about 2003) as a second test. Decide on paid data only when M27–M29 are next | M20 |
| 2 | **Who writes the contracts** | Claude writes them from the approved spec (no paid call), and the contract checker verifies coverage and every number. A paid LLM translator can come later, once hand-written contracts show what it must produce | M19 |
| 3 | **How the 2% stop behaves** (revised by the user 2026-12-03: close below 2% sells, 2.5% sells on touch) | Stop price fixed on the buy day from the weight then (0.02 ÷ weight); checked the same way as the paper's own exit (on the close, acting at the next fill); for Faber, checked at month-end like the strategy | M23 |
| 4 | **Reproduction tolerance for Century** | Annual return within 1 percentage point, Sharpe within 0.10, maximum drawdown within 3 points | M26 |
| 5 | **Fills at the signal close** | Allow as the paper-faithful run, always paired with a next-close run | M22 |

## 9. Risks

| Risk | Effect | Response |
|---|---|---|
| Century does not reproduce | Engine or contract has an error | Compare its components one by one against the paper's own contribution analysis (equal weight, equal weight plus timing; pages 20–23) |
| Free data for Faber is not faithful | Results differ from the paper for data reasons | Label proxy runs; judge the engine on Century instead |
| Three strategies need paid data | Those strategies wait | Build them only when the data is chosen |
| A spec turns out wrong during contract writing | The backtest would test the wrong rule | Fix the spec as a new version with review, never by editing the contract around it |
| Engine too slow for the stock universe | M28 stalls | Vector math across assets from M22; measure speed before M28 |

## 10. First step after approval

M19: write the contract schema and checker, then the Faber and Century contracts, and show the user both contracts beside their spec rules before any engine code.
