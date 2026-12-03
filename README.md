# QuantForge

QuantForge turns academic trading papers into testable strategies: it finds papers, extracts their rules into a reviewed specification, and backtests that specification.

1. **Research:** discover, download and split papers into sections.
2. **Strategy extraction:** an LLM pipeline reads a paper into a structured spec, with deterministic guards. Only what the paper states is extracted, and a spec must be approved before use.
3. **Backtest:** an approved spec becomes a *contract* (a JSON file of rules, each citing the spec). A deterministic engine runs it. No LLM is involved in a backtest.

> Research software, not investment advice. A backtest says nothing certain about future returns.

## Results

### A Century of Profitable Industry Trends: reproduction

Paper by Zarattini and Antonacci ([SSRN 4857230](https://ssrn.com/abstract=4857230)). A daily breakout with a trailing stop on 48 US industry portfolios (Kenneth French data library), long only, volatility sizing, up to 200% invested. July 1926 to March 2024.

| | Paper | Same-day fill, no costs | Same-day fill, 0.10% | Next-day fill, no costs | Next-day fill, 0.10% |
|---|---|---|---|---|---|
| Yearly return | 18.2% | **18.25%** | 15.04% | 16.67% | 13.49% |
| Volatility | 12.6% | **12.71%** | 12.75% | 12.93% | 12.94% |
| Sharpe ratio | 1.39 | **1.38** | 1.16 | 1.26 | 1.04 |
| Worst drawdown | 33% | **33.4%** | 35.4% | 30.9% | 34.7% |

The bold column is the like-for-like comparison: the paper assumes no costs and fills at the signal day's close. Return, Sharpe and drawdown are within the tolerances set before the run (1 point, 0.10 and 3 points).

Read it with these limits:

- **The edge is weaker recently.** From 2005, the same run gives 9.1% a year (Sharpe 0.71) without costs and 6.5% (0.53) with 0.10% costs. From 2015 with next-day fills and costs it gives 4.4%.
- **Industry portfolios are not tradable**, and the long history ignores how markets then differed from today.
- **Filling at the very close that gave the signal is optimistic.** The next-day columns show the difference.
- 0.10% per trade is an assumption, not a published rate. The strategy trades about 24 times its capital a year.

### Faber's tactical asset allocation: a stand-in test on ETFs

Paper by Mebane Faber ([SSRN 962461](https://ssrn.com/abstract=962461)). Each month, hold each of five assets (20% each) only while it is above its 10-month average, otherwise hold cash.

**This is not a reproduction.** It uses SPY, EFA, IEF, GSG and VNQ (Yahoo Finance) instead of the paper's indexes, April 2007 to November 2026.

| | Yearly return | Volatility | Sharpe ratio | Worst drawdown |
|---|---|---|---|---|
| Timing rule, no costs | 5.01% | 6.74% | 0.52 | 10.5% |
| Timing rule, 0.10% costs | 4.79% | 6.76% | 0.48 | 10.8% |
| Timing rule, 0.10%, next-day fill | 4.02% | 6.81% | 0.36 | 12.2% |
| With the added default stop, 0.10% | 4.85% | 6.65% | 0.50 | 10.2% |
| Buy and hold, same five ETFs, 0.10% | 5.12% | 12.70% | 0.28 | 46.6% |
| Buy and hold SPY | 10.48% | 15.42% | 0.58 | 50.7% |

The timing rule gave much smaller drawdowns, but **it did not earn more** than holding the same five funds, and it earned far less than SPY.

The "default stop" is a QuantForge addition for papers with no risk management, not part of Faber's rules: sell on a close that loses 2% of total capital, or at once if the price touches the 2.5% level.

Full tables, settings and run IDs: [Backtest runs](docs/spec/BACKTEST_RUNS.md).

### The Century breakout on Indian sector indices

The same buy and sell rules on eight NSE sector indices (Bank, IT, FMCG, Pharma, Auto, Metal, Media, Realty), January 2012 to October 2026. **Not a reproduction:** another market and far fewer series. Idle cash earns India's 3-month interbank rate; borrowing pays 3 points more.

| | Yearly return | Volatility | Sharpe ratio | Worst drawdown |
|---|---|---|---|---|
| Breakout, same-day fill, no costs | 14.04% | 12.90% | 1.08 | 21.7% |
| Breakout, same-day fill, 0.10% | 11.46% | 12.94% | 0.90 | 23.7% |
| Breakout, next-day fill, 0.10% | 10.55% | 13.23% | 0.83 | 24.9% |
| Nifty 50, buy and hold, no costs | 11.64% | 15.99% | 0.77 | 38.4% |
| The eight indices equally weighted, no costs | 12.61% | 16.77% | 0.79 | 46.0% |
| Cash at the interbank rate | 6.69% | | | |

- **It did not earn more than the Nifty 50.** It had a much smaller worst fall.
- The Sharpe ratios ignore the cash rate, as the paper does. Above cash, return divided by volatility is roughly 0.37 for the breakout and 0.31 for the Nifty 50.
- It trailed the Nifty 50 in 2012-2019 (10.3% against 13.1% a year) and led it from 2020 (12.8% against 9.9%). It lost money in 2025 and in 2026 to October.
- It borrows up to 100% of capital and trades about 23 times its capital a year.
- Price indices leave out dividends, the indices cannot be bought directly, and the sectors were chosen knowing their history.

## How the backtest stays honest

- Every number in a contract must appear in the spec rule or recorded decision it cites; a superseded or edited spec invalidates the contract.
- Choices a paper leaves open (exact ties, costs, data gaps, fill timing details) are asked, not defaulted.
- Each run is simulated with the paper's cost assumption and with yours.
- A test changes future prices and checks that no earlier decision changes.
- The books are reconciled on every bar.
- Data snapshots are hashed, and a run's fingerprint covers its inputs: the same inputs give identical files.
- A run on stand-in data is labelled and never judged against the paper.

## Setup

Needs Python 3.11+ and PostgreSQL.

```bash
pip install -e ".[dev]"
cp .env.example .env        # set DATABASE_URL; LLM keys are needed only for extraction
alembic upgrade head
pytest                      # database tests use a local quantforge_test database
```

Main commands:

```bash
quantforge research --help
quantforge strategy --help          # extraction and review; extraction calls a paid LLM
quantforge backtest data fetch french48_vw_daily
quantforge backtest data indices sector_indices               # NSE sector indices from Upstox
quantforge backtest data nse download --from 2010-01-01       # every NSE stock; safe to stop and resume
quantforge backtest contract check backtest_contracts/faber_gtaa.json
quantforge backtest run <contract> --config <experiment> --costs <profile>
```

**Reproducing the results above takes more than cloning.** Papers, extracted specs and price data are not in this repository. A contract only runs against its approved spec in your own database, and the experiment files name data snapshots by download date, so they need your own snapshot IDs. Downloaded data may also have been revised.

## Status

- Research and extraction pipelines: working; five strategies extracted and reviewed.
- Backtest engine: long-only daily and monthly strategies. Short selling, futures, single-stock universes and intraday strategies are not built.
- Indian data: sector index history works. NSE daily stock files can be downloaded and read, but prices are **not yet adjusted** for splits, bonuses or demergers, so they cannot be backtested yet. Check NSE's and Upstox's terms before using their data.
- Tests at the time of writing: 1182 passed, 5 skipped.

## Documentation

| Topic | File |
|---|---|
| Backtest plan and roadmap | [docs/planning/BACKTEST_PHASE_PLAN.md](docs/planning/BACKTEST_PHASE_PLAN.md) |
| Contract format | [docs/spec/BACKTEST_CONTRACT_SCHEMA.md](docs/spec/BACKTEST_CONTRACT_SCHEMA.md) |
| Data | [docs/spec/BACKTEST_DATA.md](docs/spec/BACKTEST_DATA.md) |
| Indian stock data plan | [docs/planning/NSE_DATA_PLAN.md](docs/planning/NSE_DATA_PLAN.md) |
| Engine | [docs/spec/BACKTEST_ENGINE.md](docs/spec/BACKTEST_ENGINE.md) |
| Strategy spec format | [docs/spec/STRATEGY_SCHEMA.md](docs/spec/STRATEGY_SCHEMA.md) |
| Strategy reviews | [docs/reviews/](docs/reviews/) |

## License

[MIT](LICENSE). The license covers this repository's code and documents, not the cited papers or the market data, which belong to their owners.
