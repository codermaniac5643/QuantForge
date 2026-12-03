# QuantForge — Backtesting Phase Prototype Plan

**Document:** `QuantForge_Backtesting_Prototype_Plan.md`
**Purpose:** Reference plan for designing and building the backtesting phase
**Based on:** Backtesting Phase Concept doc + architectural review
**Status:** Prototype / Reference only — not an implementation order

---

## 1. What This Phase Does

Takes the structured strategy JSON produced by Strategy Engineering and
simulates it against historical market data. No LLM is involved. The output
is a performance report with full audit trail.

```
Strategy Engineering output (JSON)
            │
            ▼
    Strategy Contract
  (schema + validation)
            │
            ▼
    Strategy Compiler
  (JSON → typed execution plan)
            │
            ▼
   Capability Resolver
  (indicators, operators, sizing)
            │
            ▼
    Rule Interpreter
  (conditions, signals, timing)
            │
            ▼
   Simulation Engine
  (orders, fills, costs, positions)
            │
            ▼
  Portfolio & Risk Layer
            │
            ▼
  Results & Diagnostics
  (trades, equity, metrics)
            │
            ▼
  Validation & Review
  (fidelity, bias, reproducibility)
```

Each layer has a single responsibility. The compiler does not simulate
trades. The metrics layer does not alter execution results.

---

## 2. Minimum Viable Prototype (Start Here)

> Build the smallest thing that proves the architecture works before
> building the full capability registry, semantic validator, and
> bias-check layer.

### Step 1 — Pick two papers with simple, unambiguous methodology

**Paper A:** Plain moving average crossover
- Entry: price crosses above 20-day SMA
- Exit: price crosses below 20-day SMA
- Sizing: fixed 1% risk per trade

**Paper B:** Simple momentum rank strategy
- Universe: top N stocks by 12-month return
- Rebalance: monthly
- Sizing: equal weight

These two papers together exercise: indicator calculation, crossover
detection, signal generation, universe selection, rebalancing, equal
weight sizing, and the full order-to-portfolio loop.

### Step 2 — Define the contract schema for just those two papers

Do not design a universal schema yet. Write the minimum JSON structure
that can express Paper A and Paper B completely. Let the schema grow
from real papers, not from imagined future papers.

### Step 3 — Build only the capabilities those two papers need

- Indicators: SMA, momentum (N-month return)
- Operators: cross-above, cross-below, rank, top-N filter
- Sizing: fixed risk per trade, equal weight
- Rebalancing: monthly calendar trigger

Register each in a simple capability registry (a dict is fine at first).

### Step 4 — Run the compiler + interpreter + simulation end to end

If the architecture works for these two papers, it will work for more
complex ones. If it breaks here, you will find out cheaply.

### Step 5 — Validate results manually

Compare the backtest output for Paper A and Paper B against a known
reference (another backtesting tool, or the paper's own reported numbers).
This is the cheapest way to catch bugs in the execution model before
building the full validation layer.

---

## 3. Strategy Contract

The boundary between Strategy Engineering and Backtesting. Everything
the backtesting engine needs to run a strategy must be in this contract.
Nothing the paper did not say should be silently invented.

### 3.1 Identity and provenance

```json
{
  "strategy_id": "uuid",
  "schema_version": "1.0",
  "paper_id": "uuid",
  "paper_title": "...",
  "strategy_name": "...",
  "description": "...",
  "asset_class": "equity",
  "markets": ["NSE"],
  "direction": "long"
}
```

### 3.2 Data requirements

```json
{
  "data_requirements": {
    "interval": "1d",
    "price_fields": ["open", "high", "low", "close", "volume"],
    "warmup_bars": 200,
    "universe": {
      "type": "index_constituents",
      "index": "NIFTY500",
      "point_in_time": true
    },
    "adjusted_prices": true,
    "auxiliary_data": []
  }
}
```

**Note on `point_in_time`:** The universe must reflect which stocks
were actually in the index on each historical date. Using today's
index composition for a 2010 backtest introduces survivorship bias.

### 3.3 Entry and exit rules

```json
{
  "entry_rules": [
    {
      "rule_id": "entry_1",
      "condition": {
        "type": "cross_above",
        "left": {"type": "price", "field": "close"},
        "right": {"type": "indicator", "name": "SMA", "params": {"period": 20}}
      },
      "timing": "next_bar_open",
      "provenance": "explicit",
      "evidence": "Section 3.2: 'Enter long when price closes above the 20-day moving average'"
    }
  ],
  "exit_rules": [
    {
      "rule_id": "exit_1",
      "condition": {
        "type": "cross_below",
        "left": {"type": "price", "field": "close"},
        "right": {"type": "indicator", "name": "SMA", "params": {"period": 20}}
      },
      "timing": "next_bar_open",
      "provenance": "explicit",
      "evidence": "Section 3.2: 'Exit when price closes below the 20-day moving average'"
    }
  ]
}
```

### 3.4 Position and portfolio rules

```json
{
  "position_sizing": {
    "method": "risk_per_trade",
    "risk_pct": 0.01,
    "stop_distance_source": "atr",
    "atr_params": {"period": 14},
    "provenance": "explicit"
  },
  "portfolio": {
    "max_concurrent_positions": 10,
    "max_exposure_pct": 0.8
  }
}
```

### 3.5 Assumptions and gaps

```json
{
  "assumptions": [
    {
      "field": "slippage",
      "value": "0.05%",
      "reason": "Not stated in paper. QuantForge default applied.",
      "provenance": "quantforge_added"
    }
  ],
  "unresolved": [
    {
      "field": "stop_loss_distance",
      "note": "Paper does not specify stop distance. ATR(14) assumed.",
      "provenance": "inferred"
    }
  ]
}
```

**Provenance values:** `explicit` | `inferred` | `quantforge_added`

A strategy with unresolved fields should not be silently executed.
Surface the gaps and require a decision before running.

---

## 4. Strategy Compiler

Converts validated strategy JSON into a typed execution representation
the engine can evaluate without further interpretation.

### Compiler pipeline

```
Strategy JSON
     │
     ▼
Schema validation         ← Is the JSON structurally valid?
     │
     ▼
Semantic validation       ← Do the rules make sense together?
     │
     ▼
Capability resolution     ← Are all required indicators registered?
     │
     ▼
Typed execution plan      ← Ready to run
```

### What the compiler must catch

- Unknown indicator or operator names
- Invalid parameter combinations (e.g. SMA period of 0)
- Missing required fields (entry timing not specified)
- Incompatible timeframes (daily strategy with tick-level data)
- Conflicting rules (two contradictory exit conditions)
- Undefined variables in formulas
- Data warmup period shorter than the longest indicator lookback

### Capability registry

Every indicator, operator, and sizing method is registered with:

- Unique name and version
- Input data requirements
- Parameter schema and validation rules
- Calculation semantics
- Output type (series, scalar, signal)
- Warmup requirement (minimum bars before first valid output)
- Reference tests

```python
# Example registry entry (conceptual)
CAPABILITY_REGISTRY = {
    "SMA": {
        "inputs": ["price_series"],
        "params": {"period": int},
        "warmup": lambda params: params["period"],
        "compute": compute_sma,
    },
    "cross_above": {
        "inputs": ["series_a", "series_b"],
        "params": {},
        "warmup": 1,
        "compute": compute_cross_above,
    }
}
```

Adding a new indicator makes it available to every compatible strategy.
No strategy-specific code required.

### Strategy execution states

| State | Meaning |
|---|---|
| `READY` | All capabilities available, no unresolved gaps |
| `PARTIALLY_SUPPORTED` | Some rules require an approved approximation |
| `REQUIRES_IMPLEMENTATION` | One or more capabilities not yet built |
| `REQUIRES_CLARIFICATION` | Methodology ambiguous or incomplete |
| `INVALID` | Fails schema or semantic validation |
| `BACKTESTED` | Simulation completed successfully |
| `FAILED` | Execution failed — reason recorded |

A strategy must not proceed to simulation in `REQUIRES_CLARIFICATION`
or `INVALID` state.

---

## 5. Rule Interpreter

Evaluates the compiled execution plan against historical data bar by bar.

### Responsibilities

- Evaluate individual conditions at each bar
- Combine conditions using the specified logical operators (AND, OR, NOT)
- Respect warmup requirements — no signals before all indicators are valid
- Track stateful rules (e.g. "has not re-entered within N bars")
- Apply timing rules — when does the signal translate to an order?
- Produce explicit signals: `ENTER`, `EXIT`, `HOLD`, `NO_ACTION`

### Timing model

This must be strict and consistent across all strategies:

| Signal calculated at | Order submitted | Executed at |
|---|---|---|
| Bar close | After close | Next bar open |
| Bar open | At open | Same bar open |
| Intrabar event | Not supported on OHLCV | — |

Look-ahead bias is usually introduced here. Enforce the timing model
at the interpreter level so individual strategies cannot accidentally
break it.

### Diagnostics

For every bar where a signal is or is not generated, the interpreter
should be able to explain:

- Which conditions evaluated to true
- Which conditions evaluated to false
- Which condition prevented an entry or exit
- What the indicator values were at that bar

This is essential for debugging extracted strategies from papers.

---

## 6. Simulation Engine

Translates signals into portfolio changes. Separate from signal
generation so execution assumptions can be changed without touching
strategy rules.

### Order lifecycle

```
Signal generated
      │
      ▼
Order created (type, quantity, price intent)
      │
      ▼
Order validated (buying power, position limits)
      │
      ▼
Fill simulated (price, slippage, partial fill)
      │
      ▼
Position updated
      │
      ▼
Cash and equity updated
```

### Fill assumptions

Every assumption must be explicit and stored in the experiment config:

- **Execution price:** next bar open by default
- **Slippage model:** fixed basis points, or percentage of ATR
- **Commission:** per trade, per share, or percentage
- **Partial fills:** not supported on liquid large-caps; flag on illiquid
- **Gaps:** if next open is through a stop price, fill at the gap open,
  not the stop price

### The same-bar ambiguity rule

When both stop-loss and take-profit are within the same OHLCV candle
and the intrabar path cannot be determined:

> **Apply the conservative rule: assume stop-loss fills first at the
> stop price.**

Document this in the experiment configuration and in every result that
was affected by it. Never pretend to know the intrabar path.

---

## 7. Position Sizing and Portfolio Management

### Strategy-level sizing methods

| Method | Description |
|---|---|
| `fixed_quantity` | Fixed number of shares or contracts |
| `fixed_capital` | Fixed dollar/rupee amount per trade |
| `pct_equity` | Percentage of current portfolio equity |
| `risk_per_trade` | Size based on entry-to-stop distance and risk % |
| `volatility_target` | Size to hit a target portfolio volatility |
| `equal_weight` | Equal allocation across all positions |

Every trade must record the sizing inputs and resulting quantity.
Sizing must be auditable.

### Portfolio-level constraints

- Maximum concurrent positions
- Maximum gross exposure (long + short as % of equity)
- Maximum single-position size
- Cash floor (minimum cash reserve)
- Drawdown circuit breaker (optional, must be explicit)

### Key principle

A paper's risk model must not be silently replaced by a QuantForge
default. If the paper does not specify position sizing, the strategy
gets `REQUIRES_CLARIFICATION` status, not a silent 1% default.

---

## 8. Historical Data and Experiment Configuration

A backtest result depends on three things: the strategy, the data,
and the execution assumptions. Keep them separate.

### Experiment configuration (separate from strategy JSON)

```json
{
  "experiment_id": "uuid",
  "strategy_id": "uuid",
  "data": {
    "provider": "...",
    "dataset_version": "...",
    "universe": "NIFTY500_point_in_time_2010_2024",
    "start_date": "2010-01-01",
    "end_date": "2024-01-01",
    "interval": "1d",
    "adjusted": true,
    "missing_data_handling": "forward_fill_max_5_bars"
  },
  "execution": {
    "starting_capital": 1000000,
    "currency": "INR",
    "commission_pct": 0.03,
    "slippage_pct": 0.05,
    "execution_price": "next_bar_open",
    "same_bar_ambiguity_rule": "stop_first"
  },
  "engine_version": "0.1.0"
}
```

The same strategy can be re-run under different experiment configs.
Any performance difference is traceable to data or execution assumptions,
not the strategy definition.

### Survivorship bias — the most important data problem

> Using today's index composition for a historical backtest inflates
> returns, sometimes dramatically.

Requirements for the data layer:

- Point-in-time universe: which stocks were in the index on each date
- Delisted stocks included in historical universe
- IPOs added only from their actual listing date
- Adjusted prices for splits and dividends

This is a data sourcing problem. Solve it before running any
momentum or universe-selection strategies.

---

## 9. Results and Diagnostics

### Trade-level record (every simulated trade)

| Field | Description |
|---|---|
| `trade_id` | Unique identifier |
| `instrument` | Symbol |
| `direction` | Long / Short |
| `entry_timestamp` | Bar datetime |
| `entry_price` | Actual fill price |
| `exit_timestamp` | Bar datetime |
| `exit_price` | Actual fill price |
| `quantity` | Shares/units |
| `gross_pnl` | Before costs |
| `net_pnl` | After all costs |
| `commission` | Total fees |
| `slippage` | Total slippage cost |
| `holding_bars` | Duration in bars |
| `exit_reason` | Signal / stop / target / end-of-data |
| `entry_signal_id` | Link to interpreter diagnostic |
| `sizing_inputs` | Inputs used to calculate quantity |

### Portfolio-level metrics

- Total return and CAGR
- Maximum drawdown and drawdown duration
- Sharpe ratio (annualized, risk-free rate explicit)
- Sortino ratio
- Win rate, average win, average loss
- Profit factor (gross wins / gross losses)
- Expectancy per trade
- Number of trades
- Average holding period
- Maximum concurrent positions
- Benchmark-relative return (if benchmark configured)

All metric definitions, annualization conventions, and treatment of
open positions at end-of-data must be documented and consistent.

### Execution diagnostics

For every trade, the system should be able to show:

- Which entry condition triggered and at what bar values
- Which exit condition triggered
- Whether any order was rejected and why
- Whether the same-bar ambiguity rule was applied
- Which execution assumptions affected this specific trade

---

## 10. Validation and Research Fidelity

A technically correct backtest can still fail to reproduce the paper's
methodology. This layer distinguishes the two.

### What can be automated

- Schema and semantic validation (compiler catches this)
- Data range covers the paper's reported backtest period
- All required indicators are registered and correctly parameterized
- Warmup period respected
- No look-ahead in bar indexing (enforced by interpreter)
- Experiment configuration recorded and reproducible

### What requires human review

- Does the executable representation faithfully match the extracted rules?
- Are indicators parameterized the way the paper intended?
- Are universe selection and rebalancing faithful to the methodology?
- Are costs realistic for the market and period?

Build a structured checklist for this review. Do not describe it as
an automated validation system until most checks are actually automated.

### Validation report structure

```
Strategy: <name>
Paper: <reference>
Experiment: <id>

AUTOMATED CHECKS
  ✓ Schema valid
  ✓ All capabilities registered
  ✓ Data covers 2000–2020 (paper period)
  ✓ Warmup period satisfied
  ✗ Universe: point-in-time data not confirmed for this dataset

MANUAL REVIEW REQUIRED
  ? Entry timing: paper says "at close" — implemented as next_bar_open
  ? Stop distance: not in paper — ATR(14) assumed (inferred)
  ? Commission: not in paper — 0.03% applied (quantforge_added)

ASSUMPTIONS APPLIED
  - Slippage: 0.05% of trade value
  - Same-bar ambiguity: stop fills first
  - Missing data: forward fill max 5 bars

RESULT
  Status: PARTIALLY_SUPPORTED
  Reason: Point-in-time universe not confirmed; stop distance inferred
```

---

## 11. Suggested Directory Structure

```
src/quantforge/backtesting/
    contracts/
        strategy_schema.py      # Pydantic models for strategy JSON
        execution_schema.py     # Pydantic models for execution plan
        experiment_schema.py    # Pydantic models for experiment config

    compiler/
        compiler.py             # Orchestrates compilation pipeline
        schema_validator.py     # Structural validation
        semantic_validator.py   # Logic and consistency checks
        capability_resolver.py  # Maps rule references to registry

    capabilities/
        registry.py             # Central capability registry
        indicators/
            sma.py
            ema.py
            atr.py
            rsi.py
            momentum.py
        operators/
            crossover.py
            comparison.py
            logic.py
        sizing/
            fixed.py
            risk_per_trade.py
            volatility_target.py
            equal_weight.py

    interpreter/
        condition_evaluator.py  # Evaluates a single condition at a bar
        rule_interpreter.py     # Combines conditions, tracks state
        signal_generator.py     # Produces ENTER/EXIT/HOLD signals
        state.py                # Stateful rule tracking

    simulation/
        engine.py               # Orchestrates the simulation loop
        clock.py                # Bar-by-bar time progression
        events.py               # Order events and lifecycle

    execution/
        orders.py               # Order creation and validation
        fills.py                # Fill simulation
        costs.py                # Commission and tax calculation
        slippage.py             # Slippage models

    portfolio/
        portfolio.py            # Portfolio state
        positions.py            # Position tracking
        accounting.py           # Cash, equity, PnL accounting
        sizing/
            calculator.py       # Routes to correct sizing method

    risk/
        trade_risk.py           # Per-trade risk checks
        portfolio_risk.py       # Portfolio-level constraints
        constraints.py          # Hard limits and circuit breakers

    data/
        loader.py               # Loads OHLCV data for an experiment
        universe.py             # Point-in-time universe management
        alignment.py            # Multi-asset calendar alignment
        validation.py           # Data quality checks

    analytics/
        trades.py               # Trade-level aggregations
        returns.py              # Return series calculation
        drawdown.py             # Drawdown analysis
        metrics.py              # All portfolio metrics
        reports.py              # Report generation

    validation/
        fidelity.py             # Rule fidelity checklist
        bias_checks.py          # Look-ahead and survivorship checks
        reproducibility.py      # Experiment reproducibility checks
```

---

## 12. Edge Cases to Design For Early

These are the problems that break naive backtesting implementations.
Design for them from day one, not as afterthoughts.

| Edge case | Risk if ignored | Solution |
|---|---|---|
| Survivorship bias | Momentum strategies look 2–3x better than reality | Point-in-time universe, mandatory |
| Look-ahead bias | Perfect entry timing that's impossible in practice | Strict bar indexing, enforced by interpreter |
| Same-bar ambiguity | Stop + target both hit in one candle | Document and apply conservative rule consistently |
| Gaps at open | Stock opens through stop price | Fill at gap open, not stop price |
| Missing bars | Forward-fill introduces phantom prices | Max fill limit, flag long gaps |
| Calendar misalignment | Multi-asset strategies use different trading calendars | Explicit alignment policy per experiment |
| Commission on rebalancing | Monthly rebalancing is expensive at scale | Record every rebalance cost |
| Partial fills | Small-cap stocks may not fill full order | Flag and record; default to full fill on liquid instruments |
| Strategy survives data end | Open positions at backtest end date | Document treatment — close at last price or exclude |
| Warm-up period | First N bars have no valid indicator output | No signals before all indicators are valid |

---

## 13. What Not to Build Yet

These are correct long-term additions. Do not build them until the MVP
prototype is working end-to-end on two papers.

- Walk-forward testing and parameter optimization
- Multi-strategy portfolio allocation
- Monte Carlo simulation
- Live data integration
- Paper trading execution
- Broker integrations
- Dashboard or UI
- Statistical robustness testing (permutation tests, etc.)
- Cross-asset correlation and hedging

Build the core loop first. Validate it on real papers. Then extend.

---

## 14. Principles to Preserve

1. **Strategy definition describes what. Engine describes how.** Never
   mix the two. A new paper is a new JSON, not a new Python class.

2. **Never silently fill gaps.** A paper that doesn't specify stop
   distance gets `REQUIRES_CLARIFICATION`, not a silent ATR default.

3. **Every assumption is recorded and attributed.** `explicit`,
   `inferred`, or `quantforge_added` — no unmarked assumptions.

4. **The same experiment must be reproducible.** Strategy version +
   data snapshot + engine version + experiment config → same result.

5. **Unsupported is better than wrong.** A strategy in
   `REQUIRES_IMPLEMENTATION` state is honest. A strategy that runs
   with a silently substituted indicator is not.

6. **Costs are not optional.** Never report gross returns without net
   returns. Commission and slippage are part of every trade from day one.

7. **Build capabilities, not strategies.** A new indicator goes into
   the registry. Future papers get it for free.
