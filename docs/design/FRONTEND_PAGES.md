# QuantForge frontend: pages

**Document:** `docs/design/FRONTEND_PAGES.md`
**Updated:** 2026-12-10
**Status:** v1 built 2026-12-10 ([WEB_APP.md](../spec/WEB_APP.md)). v2: Strategies and evidence built 2026-12-11; the agent panel (note, chat, spend) and a System page exist.
**Design reference:** `A · Aurora glass (light, violet–pink)-html.zip`, the look the app uses. The older dark mockup and the "App home" design zip were removed on 2026-12-25 (they are in git history).

Decisions already made:
- It runs on this laptop only, at 127.0.0.1.
- It uses the Aurora glass look (light, violet to pink), the same on every page.
- The review-day approval gate gets built.
- JWT login comes before the frontend.

---

## Layout (from the design reference)

- **Top bar:**
  - the QUANTFORGE logo
  - sections: Pipeline, Papers, Backtests, Paper trading, Audit log
  - a "SIMULATED MONEY" badge, the Upstox feed status, and Sign out
- **Explorer (left):** a tree of Papers → Strategies (each with its `contract.json` and backtests) → Paper accounts.
- **Main area:** editor-style tabs (Pipeline, a backtest, a contract), the page itself, and a bottom panel with Audit log, Console and Trades tabs.
- **Agent panel (right):** "reads only · cannot trade", the daily note, a chat box, and a review-list card with Open list and Freeze account.
- **Look:**
  - background #131418, panels #16171C and #17181D, borders #26282F
  - text #ECEDEF, muted text #9A9FAA
  - accent #8B7CFF; good #4FD99B; warning #FFCF8A; bad #FF8A80
  - fonts: Inter for text, JetBrains Mono for numbers and identifiers
- **Chart page:** stays white (the frozen MarketSmith design).
- **Money:** always in ₹. Every result shows what the starting money became.
- **Sign-in page:** the design links to `SignIn.dc.html`, which is not in the zip. It still needs a design.

## Who can do what

| Action | Who |
|---|---|
| Look at any page | Logged-in user |
| Upload a paper, start a paid extraction | Logged-in user, after confirming the cost |
| Approve or reject a strategy spec | Logged-in user only |
| Approve or reject review-day orders | Logged-in user only |
| Freeze or unfreeze an account | Logged-in user only |
| Edit strategy rules or the agent's policy | Nobody in the browser |
| Place orders | Nobody: these are paper accounts |

The agent can never approve, edit rules or place orders, whatever page it is on. Every approval, rejection and freeze is written to the audit log.

---

## v1: needed for the first review (31 December)

### 1. Login (built 2026-12-10)
- **What it shows:** a username and password form at `/signin/`. The server returns a JWT in an HttpOnly cookie.
- **Rules:** a session lasts 12 hours. Five wrong passwords lock sign-in for 15 minutes. Signing out ends the session. There is no sign-up page: users are made with `quantforge auth add-user`.

### 2. Overview (home)
- **Account cards:** one each for mix, momentum and low-vol. Each shows starting capital → today's value, P&L in ₹ and %, and the gap to Nifty 200.
- **Equity chart:** all three accounts' value over time, against Nifty 200.
- **Needs attention:** orders waiting for approval, frozen accounts, stale live prices, old data, the agent near its daily spending cap, papers waiting for review.
- **Status line:** next review date, data up to which day, whether the live feed is on.

### 3. Account detail (one page per account)
- **Equity:** value and drawdown over time, against the benchmark.
- **Holdings:** shares held, live price, today's change, value and weight.
- **Fills:** every fill (date, share, units, price, cost, reason). Each fill links to its chart.
- **Notes:** the ledger's notes.
- **Forward exam:** progress against its targets.
- **Controls:** freeze and unfreeze, with a reason, for the logged-in user only.

### 4. Review day / Approvals (the gate)
- **Order list:** each waiting order marked buy, sell or keep against current holdings, with units, estimated price and estimated cost.
- **Totals:** cash before and after, total cost, how many shares change.
- **Decision:** approve or reject the whole list, with a reason. Every decision goes to the audit log.
- **Why it matters:** this is the gap named in the 31 December checklist. Today only a count of waiting orders is visible.

### 5. Charts
- **What it is:** the chart page that is already built (MarketSmith design, paper-trade arrows, print and export).
- **How you get there:** from any holding, fill or trade.

---

## v1 (decided 2026-12-10): Papers

### 6. Papers
**List view:** a table of every paper with title, source, step, guard findings, extraction cost and date, filterable by step.

**One paper's journey:**

| Step | What happens | Cost |
|---|---|---|
| 1. Import | Paste an arXiv ID, or upload a PDF with its title (plus the abstract, source and link if known). PDFs only, with a size cap; the file is checked to really be a PDF. An arXiv ID already in the database opens that paper instead of adding it again. | Free |
| 2. Process | The PDF is split into sections in the background, with a status of queued → processing → done or failed. Scanned or broken PDFs show up here. | Free |
| 3. Extract | The screener first checks for a tradable strategy. Then a button reading "Extract strategy, about $X" starts the three model calls and the guards, only after you confirm. If the daily budget is used up, the page says so and does not retry. | Paid |
| 4. Review | The extracted rules sit side by side with the PDF pages they cite. Guard findings and the review checklist are shown. You approve, or reject with notes. | Free |
| 5. Backtest and adopt | An approved spec becomes a contract and a backtest, with results showing ₹ final capital. Opening a paper account for it is a separate, deliberate step. | Free |

**Existing commands it wraps:**
- `research add --source arxiv --id`
- `research acquire`
- `research ingest --file --title [--process]`
- `strategy extract single`
- `strategy review show | approve | reject`

**What the server needs:** a small background job queue (processing and extraction take minutes) that the page checks for status.

---

## v2

### 7. Strategies and evidence
- **Per strategy:** the rules, the paper it came from, its backtest results (with ₹ final capital) and its forward-exam targets.
- **Comparison:** the strategies side by side against Nifty 200.

### 8. Agent
- **Daily note:** today's note.
- **Chat:** the chat window, using the same policy-gated tools as the command line.
- **Spend:** today's model cost against the daily cap, plus recent days.
- **Audit log:** read-only and searchable. Rows can never be edited or deleted.

### 9. System health
- **Last `paper update`:** step by step, with errors.
- **Data:** the day the price data runs to, and the chart data build.
- **Upstox:** whether the token is still valid, whether the feed is on, and the age of the newest price.
- **Calendar:** the trading calendar and the next holidays.

---

## Left out on purpose

- **Editing strategy rules or the agent's policy:** these stay in files and the command line. That matches the rule that nothing automated may change strategy rules.
- **Live order placement:** the accounts are simulated.
- **Sign-up and multiple users:** one laptop, one user for now.

## Open questions for the owner

1. **Sign-in page design:** not in the design export yet. A simple page in the app's colours is built ([WEB_AUTH.md](../spec/WEB_AUTH.md)).

Decided 2026-12-10: Papers is in v1. Sessions last 12 hours. Five wrong passwords lock sign-in for 15 minutes.
