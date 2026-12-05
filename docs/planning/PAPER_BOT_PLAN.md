# Paper trading bot with agents: plan

**Date:** 2026-12-05. **State:** proposed, nothing built.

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
