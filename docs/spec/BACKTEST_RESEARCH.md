# Testing Protocol

Code: `src/quantforge/backtesting/research.py`. Settings: `research` in `config/backtest.json`. Built 2026-12-04.

```bash
quantforge backtest research trials                 # every run logged
quantforge backtest research evaluate <run_id>      # writes evaluation.md in the run folder
quantforge backtest research freeze <contract> --config <experiment> --costs <profile> --by <name>
quantforge backtest research backfill               # log saved runs made before the log existed
```

## Periods (Indian equity: every run in INR)

| Period | Dates | Allowed |
|---|---|---|
| Design | 2010-2018 | Any number of runs |
| Validation | 2019-2022 | Check the best ideas |
| Final test | 2023 onwards | Only a frozen strategy, once |

A run that reaches the final period is refused unless the same contract, settings and costs were frozen first; dates and the experiment's name may differ. A strategy already run on the final period cannot be frozen. Runs in other currencies are logged but not locked.

**Limits.** This is a guard against carelessness, not against someone editing the log files. Runs on 2023-2026 made before 2026-12-04 (Century India, Beat the Market) are in the log: those years are not unseen for this project.

## Trial log

`research_log/trials.jsonl`, one line per run, appended and never rewritten. Freezes: `research_log/freezes.jsonl`.

## Evaluation

| Item | Meaning |
|---|---|
| Benchmark table and pass marks | Drawdown within 35%; return, Sharpe and return/drawdown above Nifty 50 |
| By period and year | Strategy beside benchmark |
| Runs logged | Every run of the same strategy, any settings, costs or market |
| Deflated Sharpe | Bailey and Lopez de Prado (2014): chance the edge **over zero** exceeds what the best of that many tries shows by luck. Not over the benchmark, and without the cash rate |
| Re-sampling | Block bootstrap of daily returns: 5th, 50th, 95th percentile of return and drawdown |

**The benchmark is the Nifty 50 total returns index** (dividends reinvested), from 2026-12-04. Sector price indices used by the Century example still leave dividends out, which counts against the strategy in that comparison.

Not built: sensitivity to nearby settings, walk-forward.

## Dhan delivery costs

Profile `india_dhan_delivery`: 0.1612% of traded value per side (charges 0.1112%, assumed slippage 0.05%) plus ₹14.75 per sell order. `india_dhan_delivery_double` doubles both.
