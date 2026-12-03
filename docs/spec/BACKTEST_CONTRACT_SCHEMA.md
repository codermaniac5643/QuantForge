# Backtest Contract Schema

Code: `src/quantforge/backtesting/contract.py`, `catalogue.py`, `checker.py`. Contracts: `backtest_contracts/<contract_id>.json`.

A contract is the machine-readable form of one **approved** spec: what the strategy does. Where and when it runs belongs to the experiment config (`experiment.py`). No part of the backtest calls an LLM, and the engine holds no code for any particular strategy.

## Pins

A variant contract (`variant` other than `base`) pins the same approved base spec and marks its additions `quantforge_added`; a number so marked must be the configured default.

`strategy_id`, `paper_id`, `spec_version`, `variant` and `spec_sha256` (hash of the spec's pillars and modifications). A superseded, unapproved or edited spec makes the contract invalid.

## Parts

| Field | Meaning |
|---|---|
| `bar` | `1d` or `1mo` |
| `universe` | fixed `assets` or a named data `group`, optional `count` |
| `data` | fields and adjustment (`total_return`, `price`, `excess_return`) |
| `indicators` | name → `kind`, `inputs`, `params` |
| `long`, `short` | `entry` and optional `exit` condition trees (`gt ge lt le cross_above cross_below and or not`); operands are series names or `{"ref", "lag"}` |
| `stops` | `trailing`: follows a series, checked against the previous bar's stop. `capital_at_risk`: fixed below the price paid; a close below the level losing `risk` of capital sells, and the optional lower `touch_risk` level sells on touch. One of each per side |
| `fill`, `schedule`, `sizing`, `limits`, `cash`, `costs` | execution and money rules |
| `ties` | what happens when a comparison or a stop is exactly equal; absent until the user chooses |
| `conventions` | how a calculation is done where the paper does not say: `ema_start` (`average_of_first_period` or `first_value`), `volatility_divisor` (`sample` or `population`); absent until the user chooses |
| `decisions` | backtest choices the paper leaves open, each `accepted` (with `decided_by`) or `proposed`, with the file that records it |
| `not_used` | spec trading rules the contract leaves out, with the reason |
| `paper_results` | figures to compare a run with; each must match a reported result of the spec (value, subject, source) |

Numbers are written as the paper states them: `20%` is `{"percent": 20}`. Conditions cannot contain numbers.

Every part cites `sources`: `spec:<rule_id>`, `decision:<id>`, or `quantforge_added` (variants only). Modification rules cannot be cited.

## Checks

`quantforge backtest contract check <file>` reports one state:

| State | Cause |
|---|---|
| `INVALID` | wrong or unapproved spec, unknown source, a number not stated in any cited rule or decision, a trading rule neither used nor excused, broken series references |
| `REQUIRES_CLARIFICATION` | a `proposed` decision is cited, or an equality case has no tie rule, or a calculation the contract uses has no convention |
| `REQUIRES_IMPLEMENTATION` | an indicator or sizing method is unknown or not yet built |
| `READY` | none of the above |

The number check proves a number appears in a cited text, not that it is used in the right role. Compare with `quantforge backtest contract show <file>`.

## Who decides

Choices the paper leaves open belong to the user (2026-12-03). A new contract leaves tie cases and conventions out, so it reports `REQUIRES_CLARIFICATION`, and the user answers with `quantforge backtest contract decide <file> --by <name>`. Nothing is preselected and Enter alone chooses nothing. An agent may suggest an answer when asked, but never records one the user has not given.

**Missing bars:** the experiment config's `missing_bars` has no default. `skip` computes over the bars that exist, as if the hole were not there; `restart` begins the indicator again after a hole. In both, a condition with an unknown input is never true.

The experiment config's `held_without_price` (`hold` or `close_at_last_price`) has no default either: see [the engine notes](BACKTEST_ENGINE.md).

## Capabilities

`capabilities.py` computes the indicators, conditions, fixed and inverse-volatility weights, the gross exposure cap and the trailing stop, on date × asset tables without looking ahead. The exponential moving average weights each new bar by 2/(n+1), the usual definition.

**Costs:** the experiment config's `cost_profile` has no default, and `as_paper` or `none` are refused. Every report shows the paper's own cost assumption beside the chosen profile.

## Adding a strategy

Write a new contract. Change code only to add a missing capability to the catalogue, or a new way of trading to the engine.
