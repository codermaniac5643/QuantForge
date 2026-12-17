# QuantForge: the whole project in plain English

**For:** Kushal, preparing to explain QuantForge in an interview. Also useful to anyone who wants to use the project.
**Written:** 2026-12-11, from the code, the docs and the saved results in this repository.

> Research software, not investment advice. All money in the paper accounts is simulated.

---

## 1. The one-minute version

> "QuantForge turns academic trading papers into strategies I can actually test, and then tests them honestly.
>
> It finds a paper, reads the PDF, and uses a language model to pull out the buy, sell, stop-loss and position-size rules. The model is never trusted on its own: code checks its output for invented numbers, a person compares every rule with the PDF, and only an approved spec can be backtested.
>
> The backtest engine has no AI in it. It is deterministic, it reconciles its books on every day, and a test proves it never looks at future prices. A testing protocol stops me from tuning a strategy on the data I judge it on: years are held back, and a strategy must be frozen before it can see them.
>
> The best result, half momentum and half low-volatility on NSE stocks, beat the Nifty 200 on all four pass marks. It now runs in three simulated paper accounts with ₹25 lakh each. A policy-gated AI agent watches them, writes a daily note and answers questions, but it cannot trade or change a rule, and every action it takes is in an append-only audit log. There's a web app with sign-in for all of it, including a review-day page where I approve each account's trades before they happen."

---

## 2. The problem it solves

Thousands of trading papers claim market-beating returns. Most people who try one hit the same five problems:

1. **The rules are buried.** A 40-page PDF hides the actual buy rule in a footnote, a formula picture or an appendix.
2. **AI summaries make things up.** Ask a chatbot for "the strategy" and it fills gaps with textbook defaults, such as a 14-day ATR the paper never mentioned.
3. **Backtests lie easily.** Look-ahead bias, missing trading costs, survivorship bias, and dividends counted for the index but not for the strategy all inflate results.
4. **People tune until it works.** If you test 50 versions and keep the best, the "best" is mostly luck.
5. **The paper's market isn't your market.** A US study says little about NSE stocks with Indian costs.

QuantForge addresses each one. The guiding rule of the whole codebase is: **extract only what the paper says; never fill gaps silently; let the person decide every open choice.**

---

## 3. What the project does, end to end

```
 Find papers ─► Download PDF ─► Split into sections ─► AI extraction + code checks
                                                               │
                                                     Person reviews and approves
                                                               │
 Price data (NSE, US, your CSVs) ──► Backtest engine ◄── Contract (rules as JSON, each line cites the spec)
                                          │
                              Testing protocol (held-back years, freeze, trial log)
                                          │
                           Paper-trading accounts (simulated money, daily update)
                                          │
        AI agent (reads, explains, proposes; policy-gated) · Live prices (Upstox) · Web app
```

| Part | In one sentence | Folder |
|---|---|---|
| Research | Finds, ranks, downloads and splits papers into sections | `src/quantforge/research/` |
| Extraction | Turns a paper into a structured strategy spec, with code checks after the AI | `src/quantforge/strategy/` |
| Contracts | The rules as JSON; every number cites a spec rule or a recorded decision | `backtest_contracts/`, `backtest_rankings/` |
| Data | Downloads, checks, hashes and adjusts price data | `src/quantforge/backtesting/data/` |
| Engine | Simulates trades, costs and cash day by day, with no AI | `src/quantforge/backtesting/engine.py` |
| Testing protocol | Stops overfitting: design, validation and final periods, freezes, a trial log | `src/quantforge/backtesting/research.py` |
| Paper trading | Simulated accounts that advance one trading day at a time | `src/quantforge/backtesting/paper*.py` |
| Agent | An AI helper that can only use allowed tools, with an audit log | `src/quantforge/agent/` |
| Live prices | Upstox websocket feed into the database | `src/quantforge/prices/` |
| Web app | Sign-in, pipeline, papers, strategies, accounts, review day, charts | `src/quantforge/web/`, `web/` |

**Size:** about 33,000 lines of Python in `src/` and 22,000 lines of tests. 1,521 tests pass. 51 commits since 13 November 2026.

---

## 4. Each part: the problem we hit and how we solved it

### 4.1 Reading papers (research pipeline)

**What it does:** searches arXiv and OpenAlex, ranks papers for trading relevance, downloads the PDF (or takes one you upload), and splits it into sections with PyMuPDF.

**Problems and fixes:**
- *Papers use every heading style* (numbered, Roman numerals, capitals, dotted). An early version dropped Faber's buy rule because its heading was in capitals. **Fix:** a re-segmenter rebuilds sections from the paper's own headings and keeps very short sections that hold trading rules.
- *Formulas come out of PDFs as scrambled text.* **Fix:** formulas are rebuilt from the characters' positions on the page. Reading a picture of the page is only a backup.
- *Some tables are pictures.* They can't be read as text, so the pages are **listed as unread** on the review sheet, never ignored silently.

### 4.2 Extracting the strategy (the AI part)

**What it does:** a cheap screening call asks whether the abstract describes a tradable strategy at all. Then the model routes sections to "pillars" (entry, exit, stop-loss, position size, portfolio, costs and so on), extracts rules per pillar, and a validation call reviews the result. Extraction uses `gpt-5.4-mini` through `config/llm.json`, with a hard budget of $5 and no auto-recharge. Real runs cost **$0.02 to $0.05 per paper**.

**The big problem: the model invents things.** A real example from the audit of the "Century" paper:
- It labelled 2000–2015 "in-sample", a split that doesn't exist in the paper.
- It wrote a sizing formula `TargetVol / σ` without ever defining `TargetVol`.
- It marked pillars as present but gave them no rules.

**The fix: deterministic guards.** Plain code with no AI runs after extraction:

| Guard | What it catches |
|---|---|
| Zero-rule check | A pillar marked present with no rules |
| Undefined variables | A formula variable defined nowhere |
| Fabricated splits | An in-sample or out-of-sample label without quoted date evidence |
| Experiment scope | Results quoted without saying which experiment they came from |

Post-processing then moves misplaced rules, removes worked examples mistaken for formulas, fixes citations and records what is missing.

**Then a person must approve.** `strategy review approve` is blocked until the reviewer confirms they compared every formula with the PDF (`--formulas-checked`; the web page has a tick box). Four papers have approved specs: Century of Industry Trends, Time Series Momentum, the ORB day-trading paper and Trend Following on Stocks. A fifth spec was rejected because its numbers weren't in the paper.

**Lesson for the interview:** *don't trust an LLM's output; constrain it, check it with code, and keep a person on the decision.*

### 4.3 Contracts: making every rule traceable

A contract is a JSON file with the exact rules the engine runs. **Every number in it must appear in the approved spec rule, or in a decision recorded with the person's name.** If the spec changes, the contract stops being valid. Open choices (what to do on a tie, which costs, a data gap) are asked with `contract decide`, never defaulted.

For papers with no risk management of their own, there's an optional default stop. A close that loses 2% of total capital from the buy price sells, and touching the 2.5% level sells at once. It is the owner's rule, kept in `config/strategy.json`.

### 4.4 Data: the unglamorous half of the work

| Source | Used for |
|---|---|
| Kenneth French data (48 US industries since 1926) | Reproducing the Century paper |
| NSE daily files, 2010 to today | Every Indian stock: prices, index membership, corporate actions, F&O lists |
| NSE Indices / Upstox | Index history, Nifty 200 and Nifty 50 total-return benchmarks |
| Upstox one-minute bars | The intraday NIFTYBEES test |
| Your own CSV files | Any market |

**Problems and fixes:**
- *Splits, bonuses and rights* make raw prices jump. **Fix:** adjustments from NSE's notices, **applied only when the price confirms them.** Rights use the theoretical ex-rights price. Demergers aren't guessed; the day before is marked for selling. Over 2010–2026: 92 splits and bonuses confirmed, 17 rights applied, 23 demergers marked, 121 unexplained big moves listed (not "repaired").
- *Dividends.* The benchmark (Nifty 200 total return) includes dividends, so leaving them out of the strategy was unfair. **Fix:** dividends parsed from NSE notices (1,939 for the Nifty 50 companies alone), checked against the gap between the index's price and total-return versions (1.48% against 1.35% a year).
- *NSE's own files are sometimes wrong.* The zip for 2 January 2018 holds 2019's files; one for a Saturday holds another day. **Fix:** they are refused, and the missing day is recorded.
- *Survivorship.* Stocks were chosen from what traded at the time, including later-delisted ones, not today's index list.
- *Every dataset is a hashed snapshot.* A run's fingerprint covers its data, so a silently changed file is caught.

### 4.5 The backtest engine

**No AI inside, deterministic:** the same inputs give byte-identical results. The engine knows no strategy; a `decide()` function returns target weights, and the engine turns them into orders, costs and cash.

**How it stays honest:**
- **Look-ahead test:** a test changes *future* prices and checks that no earlier decision changes.
- **Books reconciled every day:** equity from profit and loss must equal cash plus positions to the cent, or the run stops.
- **Fills:** at the signal day's close (as many papers assume), or at the next day's open (what a real person can do). For the mix, next-open gave 14.00% a year against 14.04%, so the result isn't a timing artefact.
- **Costs:** Dhan delivery charges, 0.1612% per side plus ₹14.75 per sell, and a "doubled" profile as a stress test. Every run also shows the paper's own cost assumption.
- **Missing data stops the run** (a missing interest rate is not treated as zero), and zero equity stops it as `RUINED`.

### 4.6 The testing protocol: avoiding self-deception

This is the part most projects skip.

| Period | Years | Rule |
|---|---|---|
| Design | 2010–2018 | Try anything |
| Validation | 2019–2022 | Check the best ideas |
| Final test | 2023 onwards | Only a **frozen** strategy, **once** |

- The code **refuses** a run reaching the final period unless that exact contract, settings and costs were frozen first.
- Every run is appended to a **trial log** that is never rewritten.
- Evaluation reports a **deflated Sharpe ratio** (how likely the edge beats the luck of that many tries) and **bootstrap** ranges for return and drawdown.
- **Pass marks, written before any run:** worst drawdown within 35%, and yearly return, Sharpe ratio and return per unit of drawdown each above the benchmark.
- **The rule for each test is written down before running it**, and nothing is changed and rerun after seeing a result.

### 4.7 Results: what we actually found

**1. The Century paper was reproduced** (US industries, 1926–2024; the paper assumes no costs and same-day fills):

| | Paper | QuantForge |
|---|---|---|
| Yearly return | 18.2% | 18.25% |
| Sharpe ratio | 1.39 | 1.38 |
| Worst drawdown | 33% | 33.4% |

The honest caveat: from 2005 it gives 9.1% a year without costs and 6.5% with 0.10% costs. Industry portfolios can't be bought.

**2. The same breakout on NSE sector indices (2012–2026)** made 11.46% a year with costs, against 11.64% for the Nifty 50, but with a much smaller worst fall (23.7% against 38.4%). It didn't beat the index. In the final period it passed 3 of 4 marks, but those years weren't unseen. The owner dropped it.

**3. Momentum 30 rebuild on NSE stocks** (our version of NSE's Nifty200 Momentum 30 rules on the 200 most traded stocks) **failed its final test: 2 of 4.** It beat the index's return but fell almost twice as far.

**4. Half momentum, half low volatility (the mix)** passed:

| Mix, Dhan costs | Yearly return | Worst fall | Sharpe | ₹10 lakh became | Marks |
|---|---|---|---|---|---|
| 2011–2022 with dividends | 14.04% | 32.1% | 0.88 | ₹44.2 lakh | 4 of 4 |
| Nifty 200 with dividends, same days | 12.61% | 38.0% | 0.78 | ₹38.3 lakh | |
| **Final test 2023–Dec 2026** | **16.30%** | **22.8%** | **1.06** | **₹17.9 lakh** (from ₹10 lakh at end-2022) | **4 of 4** |
| Nifty 200 with dividends, same days | 12.67% | 17.8% | 0.95 | ₹15.8 lakh | |

**Say the caveats before they're asked:**
- With doubled costs it passes 3 of 4.
- The return-per-drawdown mark passed by 0.002, which is a tie, not a win.
- In the final period it fell further than the index.
- Half of the mix is the momentum strategy, whose 2023–2026 had already been seen.
- Over 1-year windows it beat the index only about 55% of the time, but 91–94% over 5 years.

That's why paper trading is the real exam, with the verdict at 36 months.

**What the results teach:** the best index of 2010–2018 (Alpha Low-Volatility) was the *weakest* in 2019–2022. Held-back years matter.

### 4.8 Paper trading: the forward exam

Three simulated accounts, ₹25 lakh each, opened on 4 December 2026 holding cash: `paper_mix` (the strategy under test), `paper_momentum` and `paper_lowvol` (comparisons). The Nifty 200 with dividends is a benchmark line, not an account, because an index can't be bought.

- `quantforge backtest paper update`, run each morning, fetches the NSE holiday calendar and the previous day's files, then advances every account. It stops on any failure, so no account is advanced on partial data.
- The ledger is checked against history; if the past changes, nothing is written.
- Rules, costs and fills are **locked by a hash** when the account opens. Any change means a new account and a new exam.
- A 2022 replay matched a backtest on every fill, daily value and holding.
- **Review-day gate:** on a review day each account proposes its new holdings, and **nothing fills until the owner approves.** Rejecting freezes the account. A decision made after 09:15 on the fill day is recorded as late.
- The exam: the same four marks, checkpoints at 6, 12, 24 and 36 months, with 36 months as the verdict. These were written down before the first trade.

### 4.9 The AI agent: useful but unable to do damage

The agent reads accounts, writes a daily note, answers chat questions and can propose changes. The design principle: **the model is never the security boundary; the policy is.**

- **Every action is a tool call** checked against `config/agent_policy.json` *before* it runs: allow, deny or require approval. Unlisted tools are denied by default.
- **A "never" list** no rule or approval can unlock: place or cancel orders, edit strategy rules, change fills or costs, approve requests, delete the audit log.
- **Approvals:** only the owner role can approve, never the same name that asked, and the policy is checked again at approval time.
- **Audit log:** a Postgres table with a database **trigger that refuses UPDATE and DELETE.** Each row stores who, what, the decision, the rule that decided and a hash of the policy file in force.
- **The daily note's numbers are code-written.** The model may add one paragraph, but if it contains any number not in the facts, **code deletes the paragraph.** It can't slip in a made-up figure.
- **Prompt-injection care:** file contents and facts are passed inside `<data>` blocks and treated as data. Even if the model is tricked, the policy refuses forbidden calls.
- **Cost:** `gpt-5.4-nano`, a hard limit of about ₹15 ($0.17) a day, no auto-recharge. At the limit everything falls back to code-only.

### 4.10 Live prices

A websocket client for Upstox's market feed:
- Login with a random `state` check on 127.0.0.1. The token is kept in a mode-600 file, never in `.env`.
- Binary protobuf messages are decoded by a small hand-written reader.
- Reconnects after drops, pauses after five failures in a row, and stops clearly when the token expires.
- Writes the newest price per stock about once a second; an older tick never overwrites a newer one.
- Prices older than 60 seconds are flagged STALE and are display-only; trades never use them.

### 4.11 The web app

Built with FastAPI, plain JavaScript modules (no build step) and a dark trading-terminal design. It runs on this laptop at 127.0.0.1.

| Page | What you do there |
|---|---|
| Pipeline | See paper → spec → contract → backtest → paper account at a glance, and what needs attention |
| Papers | Import from arXiv or upload a PDF, process it, run a **paid extraction only after confirming the cost**, review and approve specs |
| Strategies | Compare every strategy side by side: final ₹ capital, CAGR against Nifty 200, drawdown, the four marks, the paper account |
| Backtests | Every run, every case, final capital, report |
| Paper trading | Holdings with live prices, fills, notes; freeze or unfreeze with a reason |
| Review day | Approve or reject each account's waiting trades, and the agent's requests |
| Audit log, System | Every action, sign-ins, data freshness, token age, agent spend |
| Charts | MarketSmith-style charts with each paper trade as an arrow, print and export |

**Security, which interviewers like to ask about:**
- **Sign-in:** Argon2id password hashes. A JWT in an **HttpOnly, SameSite=Strict** cookie, 12-hour sessions, each checked against a database row so sign-out really ends it.
- **Lockout:** five wrong passwords lock sign-in for 15 minutes. The message is the same for every failure, and an unknown user still takes the time of a password check, so usernames can't be guessed.
- **CSRF:** every change needs a CSRF token header.
- **Headers:** a strict **Content-Security-Policy** (no inline scripts), `X-Frame-Options: DENY`, and no referrer.
- **Host check:** requests with an unexpected Host header are refused (blocks DNS rebinding).
- **Long jobs:** run as `quantforge` subprocesses with an argument list, **never a shell**. Uploaded files get a server-chosen name, and only real PDFs up to 50 MB are accepted.
- **From another computer:** an **SSH tunnel** (`ssh -L`), not an open port. The cookie can't be "Secure" over plain HTTP, so the server must never be exposed directly.

---

## 5. Technology, and why

| Choice | Why |
|---|---|
| Python, pandas, NumPy | The standard for data work; vectorised maths |
| PostgreSQL + SQLAlchemy + Alembic | Real constraints (an append-only trigger, enums), migrations for every schema change |
| Pydantic | Every config and contract is validated with clear errors |
| Click | One `quantforge` command with sub-commands |
| PyMuPDF | Character positions in PDFs, which formula rebuilding needs |
| OpenAI models through one LLM service | Model names live in config, never in code; budget guards on every call |
| FastAPI + uvicorn | Small, typed, easy to test with `TestClient` |
| Plain JS modules, no framework | No build step, works under a strict CSP |
| JSON for config (not YAML) | The owner's choice; one format everywhere |
| pytest, with a separate test database | Each test runs in a transaction that is rolled back |

---

## 6. Numbers worth remembering

| | |
|---|---|
| Century reproduction | 18.25% vs the paper's 18.2%, Sharpe 1.38 vs 1.39 |
| Mix 2011–2022 | 14.04% a year, 32.1% worst fall, ₹10 lakh → ₹44.2 lakh, 4 of 4 |
| Mix final test 2023–2026 | 16.30% vs Nifty 200's 12.67%, 4 of 4 (3 of 4 with doubled costs) |
| Momentum alone, final test | 2 of 4: failed |
| Extraction cost | $0.02–0.05 per paper |
| Agent budget | ~₹15 ($0.17) a day |
| Paper accounts | 3 × ₹25 lakh simulated, from 4 Dec 2026; verdict at 36 months |
| Dhan costs | 0.1612% per side + ₹14.75 per sell |
| Tests | 1,521 passing |

---

## 7. Questions you may be asked, with short answers

**"How do you stop the LLM from hallucinating rules?"**
Three layers. The prompt asks for evidence-first extraction. Deterministic guards (code, no AI) catch undefined variables, invented date splits and empty sections. A person must approve the spec after comparing formulas with the PDF. The backtest can only use an approved spec.

**"How do you know your backtest has no look-ahead bias?"**
A test changes future prices and asserts that no earlier decision changes. The engine only receives data up to the current bar. Fills can be at the next day's open, which a real trader could get.

**"Isn't 4 of 4 just luck?"**
Possibly, and I say so. The pass rule was written before the run, the final period was run once after freezing, and the trial log counts every attempt for the deflated Sharpe. The return-per-drawdown pass was a tie, and half the mix was already seen. That's why the 36-month paper-trading exam is the real verdict.

**"Why not let the AI trade?"**
Because a model can be wrong or manipulated. Trades come from fixed strategy code. The agent can only call tools the policy allows; ordering and editing rules are on a never-list nothing can unlock, and every call is audited in a table that refuses edits.

**"What was the hardest bug?"**
Good candidates:
1. Corporate actions: confirming splits and bonuses with price moves, and NSE files that are wrong at source.
2. Dividends: without them the strategy was unfairly compared with a total-return benchmark, which changed the verdict.
3. The chart store's own `manifest.json` being read as a dataset, which quietly broke the agent's facts until the end-to-end test caught it.

**"How would you scale it?"**
Move the job queue to a real worker (RQ or Celery), run the server behind HTTPS with real certificates for remote access, add walk-forward and parameter-sensitivity tests, read picture tables with a vision model, and support futures and short selling.

**"What would you do differently?"**
Write the data-adjustment and dividend handling first; it decided more verdicts than any strategy detail.

---

## 8. Honest limitations

- Short selling and futures aren't built, so Time Series Momentum waits for futures data.
- Tables that are pictures in the PDF aren't read; they're only listed.
- Our momentum and low-volatility strategies are **rebuilds** with stand-ins: the 200 most traded stocks instead of the true Nifty 200 list, and no free-float weights.
- Walk-forward and sensitivity tests aren't built.
- Live prices are for display only. Nothing is sent to a broker, by design.
- The app is single-user on one laptop.

---

## 9. How someone else can use QuantForge

### Set up (once)

```bash
git clone https://github.com/codermaniac5643/QuantForge.git
cd QuantForge
pip install -e ".[dev]"
cp .env.example .env          # set DATABASE_URL; add OPENAI_API_KEY only if you will extract papers
alembic upgrade head          # create the database tables
pytest                        # optional: needs a local quantforge_test database
quantforge auth add-user <your name>    # a login for the web app
```

### Try it with free data, no AI key

```bash
quantforge backtest data fetch french48_vw_daily     # 48 US industries since 1926
quantforge backtest data indices sector_indices      # NSE sector indices
quantforge backtest data list
```

### Turn a paper into a tested strategy

```bash
quantforge research ingest --file paper.pdf --title "<title>" --process    # or: research add --source arxiv --id <id>
quantforge strategy extract single <paper_id>                               # paid: about $0.02-0.05
quantforge strategy review show <strategy_id> --output-file review.md
quantforge strategy review approve <strategy_id> --reviewer "<name>" --formulas-checked
quantforge backtest contract check backtest_contracts/<contract>.json
quantforge backtest run backtest_contracts/<contract>.json --config backtest_experiments/<experiment>.json --costs <profile>
quantforge backtest report <run_id>
quantforge backtest research evaluate <run_id>      # the four pass marks against the benchmark
```

### Daily routine for paper trading (India)

```bash
quantforge backtest paper update      # each morning: data, then every account
quantforge prices login               # each morning: Upstox token (lasts one day)
quantforge prices run                 # in market hours: live prices
quantforge agent note                 # the agent's daily note
quantforge serve                      # the web app at http://127.0.0.1:8765/
```

On a review day, open **Review day** in the app (or run `quantforge backtest paper review show <account>`) and approve or reject each list before 09:15 the next trading day.

### Use the app from another computer

Turn on Remote Login on the Mac (System Settings → General → Sharing). Then on the other computer:
```bash
ssh -N -L 8765:127.0.0.1:8765 <mac user>@<mac name>.local
```
and open `http://localhost:8765/` there.

---

## 10. Words you may need to explain

| Word | Plain meaning |
|---|---|
| Backtest | Replaying a strategy's rules on past prices to see what would have happened |
| CAGR / yearly return | The steady yearly growth rate that turns the starting money into the final money |
| Drawdown | The fall from the highest value so far; "worst drawdown" is the deepest such fall |
| Sharpe ratio | Return divided by how much the value swings; higher means a smoother ride per unit of return |
| Benchmark | What you compare against: here the Nifty 200 including dividends |
| Total-return index | An index that includes dividends, as if they were reinvested |
| Look-ahead bias | Using information that wasn't known yet at the time of the decision |
| Survivorship bias | Testing only on companies that still exist today, ignoring the failures |
| Overfitting | Tuning rules until they fit past noise, so they fail on new data |
| Deflated Sharpe | A Sharpe ratio adjusted for how many versions were tried |
| Bootstrap | Re-sampling past returns many times to see a range of possible outcomes |
| Paper trading | Running the strategy live with simulated money |
| Momentum | Buying stocks that have risen most, adjusted for how volatile they are |
| Low volatility | Buying the steadiest stocks |
| Breakout | Buying when the price rises above its recent highest level |
| Trailing stop | A sell level that rises with the price and never falls |
| JWT | A signed token that proves you're signed in |
| CSRF | A trick where another site makes your browser send a request; the token header blocks it |
| CSP | A browser rule saying which scripts a page may run |
