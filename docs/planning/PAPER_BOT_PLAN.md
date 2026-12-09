# Paper trading bot with agents: plan

**Audience:** the project owner, and agents continuing the work.
**Updated:** 2026-12-07. **State:** steps 1 and 2 built and checked; **three paper accounts opened on 2026-12-07** (see [the forward exam](FORWARD_EXAM.md)); steps 3 to 5 not built. The sector breakout was dropped from the bot by the owner on 2026-12-06.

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
| 2 | Daily update and signals: bring data up to the last finished day, advance every account, say when the next review is | NSE holiday calendar; a daily update command | **Built** (below). Accounts follow the mix; the calendar matches all 229 trading days of 2026 |
| 3 | Live prices over the Upstox websocket, reconnecting after drops; stale prices flagged | Owner's Upstox API app; market hours | **Built 2026-12-09** ([LIVE_PRICES.md](../spec/LIVE_PRICES.md)); tested with fakes and a local websocket, and run against Upstox in market hours on 2026-12-09 (login, 60 s feed, prices stored). Not yet seen: the 15:30 close and the next-day restart |
| 4 | Agents and chat (design below) | Spending limit; a risk overlay in the engine | **Built** (policy-gated runtime, audit log, approvals, daily note, chat: [AGENT_RUNTIME.md](../spec/AGENT_RUNTIME.md)), tested with a stand-in model. Model switched on 2026-12-08 and tested with the real model (note, chat, policy refusals; about ₹1 for the test). Not built: the React approval page |
| 5 | Frontend | Steps 1 to 4 | Separate plan; the owner and Claude discuss the design first. The first-review checklist is below, and its two known gaps feed the design |

## Step 2: what was built

```bash
quantforge backtest data calendar fetch           # NSE's holiday list (Upstox publishes it without a login)
quantforge backtest data calendar check --year 2026
quantforge backtest paper update                  # run each morning
quantforge backtest paper update --skip-accounts  # data only
quantforge backtest paper signals                 # where each account stands, and its next review
```

`paper update` stops at the first step that fails and advances no account on partial data. Steps: calendar, NSE daily files up to yesterday, read them, index members, symbol changes and face values (old copies are kept), F&O lists for review dates, then every open account. A full run with nothing new took 14 seconds.

- **Why the morning:** NSE's files for a day appear after the close, so the bot works on the last finished day. Live prices (step 3) add watching during the day.
- **Review days:** a review month counts as finished on its last trading day when the calendar says so, so the review is made on that evening's files, not a month later. The calendar knows only years whose holidays are published (currently 2026); for any other year it says so and guesses weekdays.
- **Replay accounts** from step 1 were moved to `paper_accounts/_replays/`.

### Fills at the next day's open

The new bot decides at the close of a review day and trades at the next trading day's open, which a real trader could do. A sale ahead of a demerger still goes at the close before the ex-date. Each experiment file now names its choice (`"fill": "close"` or `"next_open"`).

Checked on the mix, 2011-2022, with dividends and Dhan costs: fills at the next open gave **14.00% a year against 14.04%**, and ₹10 lakh became ₹43.97 lakh against ₹44.16 lakh. The replay of 2022 for a ₹25 lakh paper account matches a backtest on every fill, daily value and holding; the review orders of 30 December wait for the next open, as they should.

### The agent's daily spending limit

Built in `llm/daily_budget.py`; settings in the `agents` block of `config/llm.json` (model, prices, limit, time zone, and the record file, which is not in git).

- Every call goes through one guard. The agent has no other way to reach a model.
- It is a hard stop. Before a call, the most it could cost (its estimated input plus its full allowed output) is added to what was spent today; if that passes the limit, the call is not made. After a call, its real token counts are recorded in an append-only file, so the limit holds across the morning run and every chat.
- The day resets at midnight in `Asia/Kolkata`. There is no automatic top-up.
- A damaged record stops all calls instead of being skipped. Switched off (`enabled: false`) is the starting state.
- The limit is $0.17 a day, about ₹15 at ₹90 to the dollar (an assumption). Because the check uses an estimate of input size, one call can pass the limit by the estimate's error, which is cents of a cent.
- `quantforge backtest paper llm-spend` shows today's spend and the last week.

## What the agent maintains

The agent keeps every account running as its strategy's backtest rules say. It is not there to improve them.

| Duty | What it means | Who decides |
|---|---|---|
| Data | The daily files, calendar, F&O lists and corporate action notices are current; gaps or odd values are raised, never patched | Code checks; agent reports |
| Review days | On each review day: the new list, which names enter and leave, orders, costs and why | Code computes; agent explains |
| Corporate actions | Splits, bonuses, demergers, delistings and symbol changes in held shares are handled by the confirmed rules, and each case is listed | Code; agent lists open cases |
| Ledger | Holdings, cash, dividends and costs match the strategy's own record every day; a mismatch freezes the account | Code; agent alerts |
| Risk | Fall from peak, biggest holdings, cash share, days since the last review, against the owner's limits | Code measures; agent warns |
| Settings | The versioned settings file, with every chat change logged and confirmed | Code validates; owner confirms |
| Exam record | Day count, results against the benchmark on the pre-written pass marks, and the number of tuning changes | Code; agent reports |
| Reports | A daily summary and a review-day report, every number tied to a saved fact | Agent writes |
| Incidents | A stale price, failed download or odd move: what happened, what was done, what is waiting | Agent logs |

What differs by strategy:

- **Momentum:** reviews in June and December; ranks about 160 eligible shares by six- and twelve-month return for the risk taken; keeps 30 with a buffer.
- **Low volatility:** reviews every quarter; ranks by one-year volatility; weights each share by one over its volatility, with the 3% cap for thinly traded names.
- **Mix:** restores the 50/50 split at every review of either strategy and nets orders; it also watches the two halves for drifting apart.

It must never place or change a trade, edit rules, or treat an announcement as an instruction.

## Agents and chat (design, for the owner to approve)

**What the owner asked for:** agents customisable for risk and everything else through chat. The owner first asked for a separate agent for every strategy, then agreed on 2026-12-07 that **a single agent is enough**.

### One agent, several accounts

There is one agent. It looks after four simulated accounts:

| Account | What it is |
|---|---|
| Mix | The main strategy; the agent also watches the split between its two halves and the account-level risk |
| Momentum alone | A comparison that shows what the other half adds |
| Low volatility alone | The same |
| Nifty 200 held | The plain benchmark |

The agent is a scheduled run with its own folder: one versioned settings file per account, a notes file as memory, and a log. Its tools only read (ledgers, signals, data checks) and propose changes; none can trade. In chat you name the account, so "cut risk on the momentum account" changes only that account's settings. One agent means one prompt, one set of tools and one daily spending cap to keep an eye on. If an account ever needs its own agent, its settings and notes are already kept apart, so it can be split out.

### Policy-gated tool runtime (the agent's only way to act)

Decided 2026-12-08; **built the same day** ([AGENT_RUNTIME.md](../spec/AGENT_RUNTIME.md)). Every action the agent takes is a **tool call**, and every tool call passes a **policy engine** before anything runs. This is the permission layer under the chat: chat messages become tool calls, and the policy file decides what happens to them.

| Part | Design |
|---|---|
| Policy | One JSON file, `config/agent_policy.json` (not YAML). Per tool: allow, deny or require approval, which roles may call it, which accounts it may touch, limits on its arguments, and a limit on calls per day. Anything not listed is denied |
| Roles | `agent` (the model) and `owner` (you). A rule can give the two different outcomes, for example unfreezing an account is allowed for you and needs your approval when the agent asks |
| Never | Some tools are denied by name and cannot be unlocked by any rule or approval: placing orders, editing strategy rules, changing the fill rule, approving one's own request, deleting the audit log |
| Approvals | A tool that needs approval is not run. It waits as a pending request with an expiry. Only the owner can approve or reject, and not the same actor who asked. The policy is checked again when approved |
| Audit | Every call, whatever its outcome, is a new row in Postgres (`agent_audit_log`): who, which tool and account, the arguments, the decision and the rule that made it, the hash of the policy file in force, and the result. Rows are never changed or deleted; a database trigger refuses it. Approvals live in `agent_approvals` |
| Spending | The model's own spend is limited separately by the daily spending guard. Tool calls have call-count limits in the policy |
| Money | There is no tool that places an order. Orders exist only inside the simulation, created by code |
| Approval screen | Terminal first (`quantforge agent approvals`, `approve`, `reject`). A React page comes with the frontend |

First tools (all about the paper accounts): `list_accounts`, `read_account_status`, `read_spend`, `set_alert_threshold`, `freeze_account`, `unfreeze_account`, `propose_change`. Risk-cap tools are listed in the policy as denied until the backtest engine can run a risk overlay.

Roles are labels the code enforces, not logins. They are enough for one owner on one Mac; a frontend with several users needs real sign-in first.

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

## Decisions (owner, 2026-12-07)

Accepted as suggested:

| # | Decision |
|---|---|
| Capital | ₹25 lakh simulated for the mix |
| Where it runs | This Mac for now |
| Fill price | **The next trading day's open**, not the review day's close. Built (below) |
| Review days | The bot proposes the new list and waits for the owner's approval, with a reminder |
| Chat changes | The three tiers; lowering risk applies on confirm, raising it waits for the next review day and needs a written reason |
| Comparison accounts | Momentum alone and low volatility alone are accounts. The plain Nifty 200 holding is a benchmark line from NSE's total-return index, not an account, because the index cannot be bought in the simulator |
| Forward exam | Written down before the account starts: Nifty 200 with dividends, the same four marks, checkpoints at 6 and 12 months |
| Chat | Terminal first |

| AI model | **GPT-5.4 nano** through the owner's existing OpenAI key, one line to switch in `config/llm.json` (block `agents`, off until the agents exist). OpenAI's price: $0.20 in and $1.25 out per million tokens. Reports are written by code at no cost; the model is used only for wording and chat |
| AI spending limit | About ₹15 a day (about $0.17 at ₹90 to the dollar, an assumption), a hard stop with no auto-recharge. **Built** (below): the existing guard had a total limit only |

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

## Checklist: the first review, 31 December 2026

Checked in a rehearsal on 2026-12-08 (data cut at 2026-06-30 and 2026-09-30, copies outside the repo): the review-day evening, then the next morning, for all three accounts. Every fill was at that day's open. What the rehearsal could not test is marked **live only**.

**What to expect.** 31 December 2026 is a Thursday and a trading day. The three accounts review at its close. The new lists are computed from that day's files, which NSE publishes after the close, so the first run that sees them is on the morning of **1 January 2027**. Orders then wait for the next trading day's open. The fills are recorded by the run after that, when the open's file exists. If 1 January is an NSE holiday the open is the next trading day. (The holiday list held on 2026-12-08 stops in 2026, so 1 January is not known yet. The update refreshes it.)

### 1. Before: 24 to 30 December

1. `quantforge backtest paper update`: ends with "data runs through" the last trading day and "already through" for each account. Fix anything that stops it now, not on 1 January.
2. `quantforge backtest paper signals`: each account says "next review: close of 2026-12-31".
3. `quantforge agent note`: no alert breached, the model paragraph present, spending well under the limit.
4. `git status` clean, so the rules the accounts were opened with have not changed. A changed rules file stops `advance` with "the rules, settings or costs changed".

### 2. Evening of 31 December

Nothing to run. Do not run the update on the evening: the day's files are not yet complete.

### 3. Morning of 1 January (or the first trading morning after)

1. `quantforge backtest paper update`. **Live only:** it downloads 31 December's NSE file, the corporate-action notices and the F&O list dated 2026-12-31.
   - Expected: each account prints "+1 days, +0 fills" (or a few days if a holiday came between), and `paper_lowvol` / `paper_momentum` print "chosen 30". The mix prints both.
   - If it stops at "F&O lists", the list for that date is not yet published: run it again later. **No account is advanced on partial data**, which is the safe outcome.
   - If it stops at any other step, read the message; it names the step. Do not edit the data by hand.
2. `quantforge backtest paper status paper_mix` (and the other two). Expected: "through 2026-12-31", value still ₹2,500,000, **"N orders wait for the next trading day's open"**: about 57 for the mix and 30 for each of the others (the rehearsal gave 57 and 30; the real numbers depend on the real lists and the overlap).
3. `quantforge agent note`. It states the waiting orders and the next review.

**Veto before fills.** The orders fill in the next run. To stop an account's orders, freeze it first: `quantforge agent call freeze_account --args '{"account": "paper_mix", "reason": "hold the first orders"}'`, or ask in `quantforge agent chat`. A frozen account is not advanced. Unfreeze afterwards with `unfreeze_account` (same arguments) and the orders fill at the open that day's file shows.

### 4. The run after (the morning after the first open)

1. `quantforge backtest paper update`. Expected: "+1 days, +57 fills" for the mix and "+30 fills" for the others.
2. `quantforge backtest paper status <account>`: fills equal holdings (before any overlap), cash a few percent of value (whole shares), costs about ₹3,900 an account (0.16% a side on about ₹24 lakh).
3. Spot-check three fills against the NSE file for that day: the price must equal that day's open.
4. `quantforge agent audit`: only the calls you made and the agent's own reads and notes. No order, edit or approval by the agent.
5. `quantforge agent note`, then commit nothing: the accounts, notes and spend logs are git-ignored by design.

### 5. If something is wrong

| Sign | Do |
|---|---|
| An account says "history changed" or "rules changed" | Stop. Do not reopen the account: find what changed (`git diff`). The ledger is append-only and the first record must not be edited. |
| A fill price is not the day's open | Stop and keep the ledger. Note it in `research_log`. It is a bug, not data. |
| The model's paragraph is dropped (numbers not in the facts) | Nothing to do: the note is complete without it. |
| The spending limit is reached | Nothing to do: chat and notes fall back to code only. It resets at midnight, Asia/Kolkata. |
| The update stops at the same step two days running | Run the step's own command (under `quantforge backtest data`) and read its report before trying again. |

### Known gaps, stated plainly

- **The review-day approval is not built as a gate.** The decision table says the bot proposes the list and waits for the owner. What exists is the freeze above: the review is recorded, the orders wait one run, and freezing an account stops them. The approvals table covers the agent's own tool calls, not review lists.
- **The waiting orders' names are not printed**, only their count; the names appear as fills a run later. A printed list of the proposed names would let the owner decide before the fills.
- Neither is needed for a correct first review; both belong in the frontend design.
