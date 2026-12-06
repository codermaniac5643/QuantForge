# Paper trading bot with agents: plan

**Date:** 2026-12-05. **State:** step 1 built and checked (2026-12-05); steps 2 to 5 not built. **The sector breakout was dropped from the bot by the owner on 2026-12-06.** Its step 1 replay (below) stays as a record.

## Standing of the strategies

Neither passed its final test ([results](../spec/BACKTEST_RUNS.md)). The bot runs them as experiments with simulated money, and every screen and report must say so.

## Rules for the bot

- Simulated orders only. No code path that sends an order to a broker.
- Trades are decided by fixed code, the same rules as the backtest.
- Agents read, check and explain. They cannot place, change or cancel a trade, or edit rules.
- No keys in git or in chat. The owner puts them in `.env`.
- Paid language-model calls have a daily spending limit set by the owner; tests use mocks.

## Steps

| # | Step | Needs | Done when |
|---|---|---|---|
| 1 | Paper ledger: account, simulated fills with Dhan costs, daily value; replay of past days | Nothing new | A replay of 2022 matches the backtest's trades and value |
| 2 | Daily signals: update data, compute what each strategy holds today | Daily data update for NSE files and sector indices; interest rate after October 2026 | Signals produced for the latest trading day |
| 3 | Live prices over the Upstox websocket, reconnecting after drops; stale prices flagged | Owner's Upstox API app; market hours | A full session recorded |
| 4 | Agents: data checker, risk watcher, trade explainer, daily report. Fixed checks first, language model only for wording and summaries | Spending limit | Each agent's output saved with the facts it used |
| 5 | Frontend | Steps 1 to 4 | Separate plan |

## Open decisions (owner)

1. Daily spending limit for the agents' language-model calls, and which model.
2. Starting paper capital for each strategy.
3. Where the bot runs: this Mac (must stay awake) or a server.

## Step 1: what was built

```bash
quantforge backtest paper open <id> <rules or contract file> --config <experiment> --costs <profile> --capital <amount> --start <date>
quantforge backtest paper advance <id> --through <date>
quantforge backtest paper replay  <id> --through <date>   # one day at a time, then compared with a backtest
quantforge backtest paper status  <id>
```

Records are under `paper_accounts/` (not in git). Trades come from the backtest's own engines. A record only grows: if rerunning gives a different past, nothing is written.

Replay of 2022, ₹10,00,000, Dhan costs: both match a backtest of the same days in fills, daily values and holdings.

| Account | Days | Fills | Costs paid | ₹10 lakh became | Index with dividends |
|---|---|---|---|---|---|
| Momentum, from 31 Dec 2021 | 249 | 118 | ₹5,207 | ₹9.17 lakh | Nifty 200: ₹10.49 lakh |
| Sector breakout, from 1 Jan 2022 | 247 | 1,163 | ₹43,281 | ₹8.94 lakh | Nifty 50: ₹10.41 lakh |

The replay found that the contract engine never trades on the last day of its data. Paper accounts now fill that day's closing orders; backtests are unchanged.

## Found in step 1, to handle in step 2 or later

| Gap | Why it matters |
|---|---|
| The ranking strategy needs to know that today is the last trading day of June or December | Needs NSE's holiday calendar |
| A demerger is seen only after its ex-date | The backtest sells the day before; live needs announced dates |
| A share with no price is not assumed delisted | The order waits and is reported; someone must close it |
| A replay cuts off prices but does not rebuild adjustments day by day | It does not prove each notice was public on that day |
| The sector strategy trades index levels in fractions | Real instruments (ETFs, whole units) are not chosen. 183 of its 2022 orders were under ₹1,000, each sale paying the flat fee |
