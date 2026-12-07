# Paper trading bot with agents: plan

**Audience:** the project owner, and agents continuing the work.
**Updated:** 2026-12-07. **State:** step 1 built and checked; step 2 started (the paper account now follows the mix); steps 3 to 5 not built. The sector breakout was dropped from the bot by the owner on 2026-12-06.

## Standing of the strategies

| Strategy | Backtest 2011-2022, with dividends and Dhan costs | Final test 2023-2026 | In the bot? |
|---|---|---|---|
| **Half Momentum 30, half Low Volatility 30 (the mix)** | 14.0% a year, 32.1% worst fall, 4 of 4 marks | 16.3%, 22.8% fall, 4 of 4 (3 of 4 with doubled costs); half of it already seen | **Yes, the headline strategy** |
| Momentum 30 alone | 15.3%, 35.5% fall, 3 of 4 | Run earlier, 2 of 4 | As a comparison account |
| Low Volatility 30 alone | 10.7%, 34.3% fall, 1 of 4 (without dividends) | Never run | As a comparison account |
| Sector breakout | Trails its index in most windows | 3 of 4 | Dropped |

Paper trading is now the only unseen test, since 2023-2026 has been seen for everything. Every screen and report says that the strategies are experiments with simulated money.

## Rules for the bot

- Simulated orders only. No code path that sends an order to a broker.
- Trades are decided by fixed code, the same rules as the backtest.
- Agents read, check, explain and propose. They cannot place, change or cancel a trade, or edit rules.
- No keys in git or in chat. The owner puts them in `.env`.
- Paid language-model calls have a daily spending limit set by the owner; tests use mocks.

## Steps

| # | Step | Needs | State |
|---|---|---|---|
| 1 | Paper ledger: account, simulated fills with Dhan costs, daily value; replay of past days | Nothing new | **Built** |
| 2 | Daily signals: update data, work out what each strategy holds today | NSE holiday calendar; a daily update command | **Started:** accounts follow the mix and its 2022 replay matches a backtest. Still to build: the calendar, the daily update, review-day signals |
| 3 | Live prices over the Upstox websocket, reconnecting after drops; stale prices flagged | Owner's Upstox API app; market hours | Not built |
| 4 | Agents and chat (design below) | Spending limit; a risk overlay in the engine | Not built |
| 5 | Frontend | Steps 1 to 4 | Separate plan |

## Agents and chat (design, for the owner to approve)

**What the owner asked for:** a separate agent for every strategy, and each one customisable for risk and everything else through chat.

### Accounts and agents

| Account | Agent | Role |
|---|---|---|
| Mix | Mix manager | Owns the split between the two halves and the account-level risk |
| Momentum alone | Momentum agent | Runs the strategy; the comparison that shows what the other half adds |
| Low volatility alone | Low-volatility agent | Same |

An agent is a scheduled run with its own folder: versioned settings, a notes file as memory, and a log. Its tools only read (ledger, signals, data checks) and propose changes; none can trade. One chat window routes each message to the right agent, so "cut risk on momentum" reaches the momentum agent.

### What chat can change

| Tier | Examples | How it applies |
|---|---|---|
| 1. Operating | Pause or resume, alert limits, report time, paper cash added or taken out, a lower cap on one share's weight | The agent turns the message into a structured setting, the code checks it against allowed ranges, the owner types confirm, it applies from the next trading day |
| 2. Risk overlay | Cut to a lower invested share after a fall of a set size, a stop on single shares, scaling by volatility | Only if the backtest engine can also run the rule. The agent shows what the rule would have done over 2011 to 2026 before confirming, labelled as tuning and counted as a trial |
| 3. Strategy rules | Number of shares, windows, stock list | **Not editable on a running account.** It creates a new variant with a new account, a fresh start and its own trial count |

Every change goes into an append-only log with who, when, the old and new values and the reason. Changes are never free text: a message becomes a structured change the code validates, and the agent cannot run commands.

### Language-model use

The model writes explanations and summaries and turns chat into structured changes. Every number comes from code and is cited to a saved fact. Notices and news are treated as data, never as instructions. A failure (stale prices, missing data, a ledger that no longer matches) freezes the account and alerts the owner; the agent does not guess.

## Suggestions

1. **Pre-register the forward exam.** Write down the start date, the benchmark, the four pass marks and the checkpoints (for example 6 and 12 months) now. Reports then say "day N of the exam" and judge only against those.
2. **Make risk changes easy to lower and slow to raise.** Lowering risk applies on confirm. Raising it waits for the next review day and needs a written reason.
3. **Show a tuning counter.** Each tier 2 change counts as a trial, and reports show the count, as the research log does for backtests.
4. **Run control accounts beside the mix** (momentum alone, low volatility alone, and a plain Nifty 200 holding). They cost nothing and show whether the mix earns its place live.
5. **Use more capital than ₹10 lakh for the mix.** In the 2022 replay ₹10 lakh spread over 53 shares left holdings as small as ₹2,800, and six orders on the last day were "less than one share affordable". I suggest ₹25 lakh simulated.
6. **Add a data-health check** for corporate actions and delistings, the biggest risk in live running.
7. **Keep a realism log** comparing simulated closing fills with live prices near the close, to measure slippage.
8. **Chat must stay honest.** When asked "how would this do", the agent answers only with labelled backtest figures and their limits.
9. **Start chat in the terminal**, then move it into the frontend.

## Open decisions (owner)

1. Daily spending limit for the agents' language-model calls, and which model.
2. Starting paper capital (suggested ₹25 lakh for the mix).
3. Where the bot runs: this Mac (must stay awake) or a server.
4. On review days: the bot proposes the new list and applies it at the close unless the owner vetoes, or it waits for approval.
5. Whether to run the control accounts (suggested yes).
6. Whether chat starts in the terminal (suggested yes).

## Step 1: what was built

```bash
quantforge backtest paper open <id> <rules or contract file> --config <experiment> --costs <profile> --capital <amount> --start <date>
quantforge backtest paper advance <id> --through <date>
quantforge backtest paper replay  <id> --through <date>   # one day at a time, then compared with a backtest
quantforge backtest paper status  <id>
```

Records are under `paper_accounts/` (not in git). Trades come from the backtest's own engines. A record only grows: if rerunning gives a different past, nothing is written.

Replay of 2022, ₹10,00,000, Dhan costs: all three match a backtest of the same days in fills, daily values and holdings.

| Account | Days | Fills | Costs paid | ₹10 lakh became | Index with dividends |
|---|---|---|---|---|---|
| Momentum, from 31 Dec 2021 | 249 | 118 | ₹5,207 | ₹9.17 lakh | Nifty 200: ₹10.49 lakh |
| Sector breakout, from 1 Jan 2022 | 247 | 1,163 | ₹43,281 | ₹8.94 lakh | Nifty 50: ₹10.41 lakh |
| **Mix, from 31 Dec 2021 (with dividends)** | 249 | 225 | ₹4,587 | **₹9.84 lakh** | Nifty 200: ₹10.49 lakh |

The replay found that the contract engine never trades on the last day of its data. Paper accounts now fill that day's closing orders; backtests are unchanged.

## Found in step 1, to handle in step 2 or later

| Gap | Why it matters |
|---|---|
| The ranking strategies need to know that today is the last trading day of March, June, September or December | Needs NSE's holiday calendar |
| A demerger is seen only after its ex-date | The backtest sells the day before; live needs announced dates |
| A share with no price is not assumed delisted | The order waits and is reported; someone must close it |
| A replay cuts off prices but does not rebuild adjustments day by day | It does not prove each notice was public on that day |
