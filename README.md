<div align="center">

# ⚒️ QuantForge

**Turn academic trading papers into rules you can read, check and backtest.**

![Python](https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-required-4169E1?logo=postgresql&logoColor=white)
![Tests](https://img.shields.io/badge/tests-1640%20passed-2ea44f)
![Backtest](https://img.shields.io/badge/backtest-deterministic-8A2BE2)
[![License: MIT](https://img.shields.io/badge/license-MIT-yellow)](LICENSE)

[Results](#-results) · [The app](#-the-app) · [How it works](#-how-it-works) · [Quick start](#-quick-start) · [Walkthrough](#-from-pdf-to-backtest) · [Commands](#-command-reference) · [Docs](#-documentation)

</div>

> ⚠️ Research software, not investment advice. A backtest says nothing certain about future returns.

---

## ✨ Why QuantForge

| | |
|---|---|
| 📄 **Paper in, strategy out** | Finds papers, splits them into sections and extracts buy, sell, stop and position-size rules into a structured spec |
| 🔍 **Nothing invented** | Only what the paper states is extracted. A spec must be reviewed and approved before use |
| 🧾 **Every rule is traceable** | A backtest *contract* cites the spec rule or recorded decision behind each line |
| ⚙️ **No AI inside the backtest** | A deterministic engine. The same inputs give identical files |
| 🙋 **You make the open choices** | Ties, costs and data gaps are asked, never silently defaulted |
| 🌏 **Beyond the paper's market** | US industry data, NSE sector indices, or your own price files |

## 📊 Results

### A Century of Profitable Industry Trends: reproduced

Zarattini and Antonacci ([SSRN 4857230](https://ssrn.com/abstract=4857230)). A daily breakout with a trailing stop on 48 US industry portfolios, long only, volatility sizing, up to 200% invested. **July 1926 to March 2024.**

| | 📄 Paper | ✅ Same-day fill, no costs | Same-day, 0.10% | Next-day, no costs | Next-day, 0.10% |
|---|---|---|---|---|---|
| Yearly return | 18.2% | **18.25%** | 15.04% | 16.67% | 13.49% |
| Volatility | 12.6% | **12.71%** | 12.75% | 12.93% | 12.94% |
| Sharpe ratio | 1.39 | **1.38** | 1.16 | 1.26 | 1.04 |
| Worst drawdown | 33% | **33.4%** | 35.4% | 30.9% | 34.7% |

The bold column is the like-for-like comparison: the paper assumes no costs and fills at the signal day's close. Other figures, such as market alpha and beta and the number of signals, also come out close; [three do not](docs/spec/BACKTEST_RUNS.md#century-further-figures-against-the-paper-2026-12-04).

> **Read it honestly:** from 2005 the same run gives 9.1% a year without costs and 6.5% with 0.10% costs. Industry portfolios cannot be bought, and filling at the signal's own close is optimistic.

### The same breakout rules on Indian sector indices

Eight NSE sector indices (Bank, IT, FMCG, Pharma, Auto, Metal, Media, Realty), **January 2012 to October 2026**. Not a reproduction: another market and far fewer series. Idle cash earns India's 3-month interbank rate; borrowing pays 3 points more.

| | Yearly return | Volatility | Sharpe ratio | Worst drawdown |
|---|---|---|---|---|
| Breakout, same-day fill, no costs | 14.04% | 12.90% | 1.08 | 21.7% |
| **Breakout, same-day fill, 0.10%** | **11.46%** | **12.94%** | **0.90** | **23.7%** |
| Breakout, next-day fill, 0.10% | 10.55% | 13.23% | 0.83 | 24.9% |
| Nifty 50, buy and hold, no costs | 11.64% | 15.99% | 0.77 | 38.4% |
| Eight indices equally weighted, no costs | 12.61% | 16.77% | 0.79 | 46.0% |
| Cash at the interbank rate | 6.69% | | | |

- 📉 **It did not earn more than the Nifty 50.** It had a much smaller worst fall.
- The Sharpe ratios ignore the cash rate, as the paper does. Above cash, return divided by volatility is roughly 0.37 for the breakout and 0.31 for the Nifty 50.
- It trailed the Nifty 50 in 2012-2019 (10.3% against 13.1% a year), led it from 2020 (12.8% against 9.9%), and lost money in 2025 and in 2026 to October.
- Price indices leave out dividends, the indices cannot be bought directly, and the sectors were chosen knowing their history.

Full tables, settings and run IDs: **[Backtest runs](docs/spec/BACKTEST_RUNS.md)**.

### Which equity ideas hold up in India? NSE factor indices

Before building stock strategies, official NSE total-return indices were compared with the Nifty 200 on two periods. **These are NSE's indices, not QuantForge strategies, and carry no trading costs, fund fees or taxes.** The capital column shows what ₹10 lakh (₹1,000,000) at the start of each period became.

| Design period, 2010-2018 | Yearly return | Worst drawdown | Sharpe ratio | ₹10 lakh became |
|---|---|---|---|---|
| Nifty 200 (benchmark) | 10.02% | 30.5% | 0.70 | ₹23.3 lakh |
| Nifty 50 | 9.95% | 27.2% | 0.69 | ₹23.2 lakh |
| Nifty200 Momentum 30 | 18.13% | 25.2% | 1.09 | ₹43.7 lakh |
| Nifty100 Low Volatility 30 | 14.60% | 15.0% | 1.15 | ₹33.4 lakh |
| Nifty200 Quality 30 | 15.90% | 15.5% | 1.22 | ₹37.0 lakh |
| Nifty Alpha Low-Volatility 30 | 19.88% | 16.8% | 1.55 | ₹49.8 lakh |
| Half momentum, half low volatility (computed here) | 16.45% | 20.1% | 1.16 | ₹38.5 lakh |

| Validation period, 2019-2022 | Yearly return | Worst drawdown | Sharpe ratio | ₹10 lakh became | Pass marks |
|---|---|---|---|---|---|
| Nifty 200 (benchmark) | 15.06% | 38.0% | 0.80 | ₹17.4 lakh | |
| Nifty 50 | 15.25% | 38.3% | 0.79 | ₹17.5 lakh | |
| **Nifty200 Momentum 30** | **18.14%** | **34.0%** | **0.87** | **₹19.3 lakh** | **4 of 4** |
| **Half momentum, half low volatility** | **16.08%** | **31.5%** | **0.88** | **₹18.0 lakh** | **4 of 4** |
| Nifty100 Low Volatility 30 | 13.68% | 30.6% | 0.83 | ₹16.6 lakh | 3 of 4 |
| Nifty200 Quality 30 | 12.82% | 29.1% | 0.77 | ₹16.1 lakh | 2 of 4 |
| Nifty Alpha Low-Volatility 30 | 11.66% | 31.0% | 0.70 | ₹15.4 lakh | 1 of 4 |

Pass marks: worst drawdown within 35%, and yearly return, Sharpe ratio and return/drawdown all above the Nifty 200.

- 🔁 **The best index of 2010-2018 was the weakest in 2019-2022.** That is why years are held back.
- ⚠️ **Hindsight flatters these figures.** Much of this history was calculated after the fact: NSE dates the [Momentum 30 launch](https://www.niftyindices.com/Factsheet/Factsheet_Nifty200_Momentum30.pdf) to 25 August 2020. The other launch dates were not checked.
- 🧪 **A simpler home-made momentum rule did not pass.** Exploratory 10-stock versions earned more than the index only with much larger falls (45%), or failed outright once scaled for volatility ([previews](docs/spec/BACKTEST_RUNS.md)).
- 🔒 The 2023 onwards final test period has not been looked at for these indices.

## 🖥 The app

`quantforge serve` opens a web app for the whole path, from a paper to a paper-trading account. Every person gets a private workspace: their own papers, specs, backtests and accounts. The screenshots below use a demo account and sample data.

| | |
|---|---|
| ![Home](docs/screenshots/home.png) | ![Papers](docs/screenshots/papers.png) |
| **Home**: the five steps from paper to trade, and what is waiting for you | **Papers**: your library, where each paper is, and delete (blocked while a job runs) |

**Extraction shows its progress.** A running extraction has a live bar, the current step, how long earlier parts took and the time so far. The page updates in place and does not blink, and you can leave and come back.

![Extraction progress](docs/screenshots/paper-extracting.png)

**It tells you what the paper did not say.** Each spec has a panel for the nine strategy parts: found, partial or not found, with what is missing and what that means for a backtest. For each gap you can **write your own** rule (kept as a separate variant), **leave it out**, or **copy the spec to your own AI** (prompt, markdown or JSON) and paste its answer back. Nothing is filled in for you.

![Spec coverage](docs/screenshots/spec-coverage.png)

**Plans.** Free gives 2 paid extractions a day (midnight India time); Pro and Premium are shown with prices to come. Runs on your own API key are not counted. There is no checkout yet. An admin can look at users' papers and plans, read only. Single sign-on through a central OAuth server is optional.

![Plans](docs/screenshots/plans.png)

**Charts.** A MarketSmith-style chart of NSE shares on the same adjusted prices the backtests use ([CHARTS.md](docs/spec/CHARTS.md)).

![Charts](docs/screenshots/charts.png)

## 🧭 How it works

```mermaid
flowchart LR
    A[🔎 Find papers] --> B[📥 Get the PDF]
    B --> C[✂️ Split into sections]
    C --> D[🤖 LLM extraction<br/>+ deterministic guards]
    D --> E{👤 Review<br/>and approve}
    E --> F[🧾 Strategy contract]
    G[(📈 Price data)] --> H
    F --> H[⚙️ Backtest engine]
    H --> I[📋 Report and<br/>paper comparison]
```

| Stage | What happens | Uses a paid LLM? |
|---|---|---|
| **Research** | Discover, rank, download and process papers | Optional relevance scoring, set in `config/llm.json` |
| **Extraction** | Read the paper into a structured spec | **Yes** |
| **Review** | You compare the spec with the PDF and approve it | No |
| **Backtest** | Check the contract, load data, simulate, report | No |

## 🚀 Quick start

**You need:** Python 3.11+ and PostgreSQL.

```bash
git clone https://github.com/codermaniac5643/QuantForge.git
cd QuantForge
pip install -e ".[dev]"

cp .env.example .env      # set DATABASE_URL
alembic upgrade head      # create the tables
pytest                    # database tests use a local quantforge_test database

quantforge --help
```

| Setting in `.env` | Needed for |
|---|---|
| `DATABASE_URL` | Everything that stores papers, specs or runs |
| `OPENAI_API_KEY` | Strategy extraction |
| `OPENROUTER_API_KEY` | Research-phase LLM scoring |
| `QUANTFORGE_ENV=production` | Quieter output (hides SQL logging) |

**Try it without any LLM key** by downloading public data:

```bash
quantforge backtest data fetch french48_vw_daily        # 48 US industries since 1926
quantforge backtest data indices sector_indices         # NSE sector indices
quantforge backtest data minutes niftybees              # one-minute ETF bars since 2022
quantforge backtest data list
```

## 🛠 From PDF to backtest

Replace anything in `<angle brackets>`.

### 1️⃣ Add a paper

```bash
# a PDF you downloaded yourself
quantforge research ingest --file paper.pdf --title "<paper title>" \
    --source ssrn --source-id <ssrn_id> --process

# or discover and fetch from open sources
quantforge research search --limit 20
quantforge research rank
quantforge research add --source arxiv --id <arxiv_id>
quantforge research acquire --paper-id <paper_id>
quantforge research process --paper-id <paper_id>
```

### 2️⃣ Extract the strategy 💳

```bash
quantforge strategy extract single <paper_id>       # calls a paid LLM
quantforge strategy report <paper_id> --output-file spec.md
```

### 3️⃣ Review and approve

```bash
quantforge strategy review list
quantforge strategy review show <strategy_id> --output-file review.md
quantforge strategy review approve <strategy_id> --reviewer "<your name>"
# add --formulas-checked once you have compared each listed formula with the PDF
```

### 4️⃣ Write and check the contract

A contract is a JSON file in `backtest_contracts/`. See the [contract format](docs/spec/BACKTEST_CONTRACT_SCHEMA.md).

```bash
quantforge backtest contract check  backtest_contracts/<contract>.json
quantforge backtest contract show   backtest_contracts/<contract>.json    # beside the cited rules
quantforge backtest contract decide backtest_contracts/<contract>.json --by "<your name>"
```

Optional safety stop, only for papers with no risk management of their own:

```bash
quantforge backtest contract add-default-risk backtest_contracts/<contract>.json
```

It sells on a close that loses 2% of total capital, or at once if the price touches the 2.5% level. Both figures are in `config/strategy.json`.

### 5️⃣ Get data

```bash
# your own CSV files, one per asset
quantforge backtest data import <name> \
    --asset <asset>=<file.csv> --date-column Date --price-column Close \
    --adjustment price --source "<where from>"

quantforge backtest data check <dataset_id> --contract backtest_contracts/<contract>.json
```

### 6️⃣ Run and compare

```bash
quantforge backtest run backtest_contracts/<contract>.json \
    --config backtest_experiments/<experiment>.json \
    --costs per_trade_0_10pct

quantforge backtest report  <run_id>
quantforge backtest compare <run_id>      # against the paper's figures
```

Every run asks for your costs and shows them **beside** the paper's own assumption.

## 📚 Command reference

<details>
<summary><b>🔎 Research</b>: <code>quantforge research …</code></summary>

| Command | Does |
|---|---|
| `search` | Discover papers from arXiv and OpenAlex |
| `rank` | Show ranked candidates |
| `report` | Write a ranked shortlist |
| `add` | Register a paper by arXiv ID |
| `ingest` | Add a PDF you already have |
| `acquire` | Download PDFs |
| `process` | Extract text and sections |
| `status` | Pipeline counts, or one paper's detail |

</details>

<details>
<summary><b>🧠 Strategy</b>: <code>quantforge strategy …</code></summary>

| Command | Does |
|---|---|
| `extract single` / `extract batch` | Run LLM extraction (paid) |
| `status` | Specs grouped by status |
| `report` | Readable report of a spec |
| `review list` / `show` / `approve` / `reject` | Review workflow |
| `variant create` / `list` / `show` / `add-default-risk` | Variants of an approved spec |

</details>

<details>
<summary><b>📈 Backtest</b>: <code>quantforge backtest …</code></summary>

| Command | Does |
|---|---|
| `contract check` / `show` / `decide` / `add-default-risk` | Work with strategy contracts |
| `data fetch <source>` | Download a configured public source |
| `data import` | Load your own CSV prices |
| `data list` / `check` | See and verify stored snapshots |
| `data indices <group>` | NSE index history from Upstox |
| `data total-return <index>` | Total-return index history from NSE Indices |
| `data minutes <instrument>` | One-minute bars from Upstox; safe to stop and resume |
| `data nse download` / `status` / `build` | Every NSE stock, day by day; safe to stop and resume |
| `data nse members` / `adjust` | Index members on each date; prices adjusted for splits, bonuses and rights |
| `run` | Backtest a contract |
| `report` / `compare` | Read a saved run |
| `research trials` / `evaluate` / `freeze` | Locked final test period, run log, deflated Sharpe, benchmark pass marks |

</details>

<details>
<summary><b>📒 Paper trading</b>: <code>quantforge backtest paper …</code></summary>

| Command | Does |
|---|---|
| `paper open <id> <rules> --config … --costs … --capital … --start …` | Open a simulated account |
| `paper update` | Each morning: new data, then every open account (frozen ones are skipped) |
| `paper signals` / `status <id>` | Where each account stands and its next review |
| `paper replay <id> --through <date>` | Step through past days and compare with a backtest |
| `paper llm-spend` | What the agent's model has cost today, against the daily limit |
| `data calendar fetch` / `check` | NSE's trading calendar |

</details>

<details>
<summary><b>🤖 Agent</b>: <code>quantforge agent …</code></summary>

Every action the paper-bot agent takes is a tool call judged by a JSON policy ([AGENT_RUNTIME.md](docs/spec/AGENT_RUNTIME.md)) and written to an append-only audit log in Postgres.

| Command | Does |
|---|---|
| `agent policy` | Check the policy file and show what it allows, denies and never allows |
| `agent call <tool> --args '{…}' --role agent` | Call a tool through the policy |
| `agent approvals` / `approve <id> --by <name>` / `reject <id> --by <name>` | The owner's approval queue |
| `agent note [--no-model]` | Write today's note: facts for every account, plus a checked paragraph from the model |
| `agent chat --by <name>` | Talk to the agent; `/approve`, `/reject`, `/approvals` work without the model |
| `agent audit` | The latest audit rows |

</details>

<details>
<summary><b>📡 Live prices</b>: <code>quantforge prices …</code></summary>

Display only: live prices never change a ledger ([LIVE_PRICES.md](docs/spec/LIVE_PRICES.md)). Needs your Upstox keys in `.env`.

| Command | Does |
|---|---|
| `prices login` | Once a day: log in to Upstox; the token is saved for today |
| `prices status` | Token valid? Market open? Age of the newest price |
| `prices run` | In market hours: stream prices for what the accounts hold, plus Nifty 200, into the database |
| `prices show` | The stored prices, change from the previous close, age, STALE flag |
| `prices lookup <SYMBOL>` | An NSE symbol's Upstox instrument key |

</details>

<details>
<summary><b>🖥 App and chart page</b>: <code>quantforge serve</code>, <code>quantforge charts build</code></summary>

The app ([WEB_APP.md](docs/spec/WEB_APP.md)) is plain HTML, CSS and JavaScript in `web/app/` (no build step), in a light violet-to-pink glass design. A navbar groups research, strategies, paper trading and the agent, and a Plans page is ready for paid plans later. It covers paper import (arXiv or PDF), processing, paid extraction (asks first) and spec review, plus backtests with final capital, the paper accounts with live prices, the **review-day gate** (approve or reject each account's waiting list), the audit log, and the agent's note and chat.

A MarketSmith-style chart of any of about 1,250 NSE shares, using the same adjusted prices the backtests use, with the Nifty 200 band and a relative-strength line ([CHARTS.md](docs/spec/CHARTS.md)). Every paper fill shows as an arrow. A trade list shows P&L, and each account's starting and final capital is shown. Charts print to A4 or export as PDF, JPG or PNG. It is read only, runs on 127.0.0.1 only, and needs a sign-in ([WEB_AUTH.md](docs/spec/WEB_AUTH.md)): run `alembic upgrade head` and `quantforge auth add-user <name>` once.

| Command | Does |
|---|---|
| `charts build` | Rebuild the chart prices and bring the Nifty 200 benchmark up to date (about a minute; `paper update` also does it) |
| `serve` | Open the app at http://127.0.0.1:8765/ (charts at `/charts/`; `--port`, `--no-browser`). The app is plain files in `web/app/`: no build step |
| `backtest paper review show\|approve\|reject <account>` | The review-day list from the terminal; `paper update` waits until it is decided |
| `auth add-user <name>` | Create a web user (hidden password prompt). Also: `passwd`, `users`, `unlock`, `disable`, `enable`, `end-sessions`, `events` |
| `charts export` | Printable charts (with the paper-trade arrows) of every traded share into `outputs/charts` |

</details>

Add `--help` to any command for its options.

## 🛡 How the backtest stays honest

- Every number in a contract must appear in the spec rule or recorded decision it cites; a superseded or edited spec invalidates the contract.
- Each run is simulated with the paper's cost assumption and with yours.
- A test changes future prices and checks that no earlier decision changes.
- The books are reconciled on every bar.
- The final test period is locked until a strategy is frozen, and every run is logged ([protocol](docs/spec/BACKTEST_RESEARCH.md)).
- Data snapshots are hashed, and a run's fingerprint covers its inputs.
- A run on stand-in data is labelled and never judged against the paper.

## 🗂 Project layout

```
src/quantforge/
├── research/        discovery, download, PDF processing
├── strategy/        extraction pipeline, guards, review, variants
├── backtesting/     contracts, data, engine, metrics, reports
├── llm/             providers, prompts, budget limits
└── cli/             the quantforge command
backtest_contracts/     strategy rules as JSON
backtest_experiments/   market, dates and run settings
config/                 models, budgets, data sources, cost profiles
docs/                   specs, plans, reviews
```

## 🚧 Status and roadmap

| Area | State |
|---|---|
| Research and extraction pipelines | ✅ Working |
| Long-only daily and monthly backtests | ✅ Working |
| NSE sector index data | ✅ Working |
| NSE individual stocks | ✅ Downloaded from 2010, adjusted for splits, bonuses and rights, with dividends and F&O lists ([data notes](docs/spec/BACKTEST_DATA.md)) |
| Intraday, one instrument, long and short | ✅ Working |
| Changing stock lists: ranking strategies, half-yearly or quarterly reviews | ✅ Working |
| Paper trading accounts and daily update | ✅ Working ([plan](docs/planning/PAPER_BOT_PLAN.md), [forward exam](docs/planning/FORWARD_EXAM.md)) |
| Policy-gated agent runtime, audit log, approvals | ✅ Working |
| Agent chat and daily note | ✅ Working (small model, daily spending cap) |
| Live prices (Upstox websocket) | ✅ Working, display only |
| Chart page with paper trades, print and export | ✅ Working ([CHARTS.md](docs/spec/CHARTS.md)) |
| Web sign-in (JWT, 12-hour sessions, lockout, CSRF) | ✅ Working ([WEB_AUTH.md](docs/spec/WEB_AUTH.md)) |
| Multi-user app: private workspaces, plans and daily extraction limits, admin view, extraction progress, coverage panel, copy to your AI, delete | ✅ Working ([plans](docs/spec/PLANS_AND_PRIVACY.md)); no payment yet |
| App: pipeline, papers, strategies and evidence, backtests, paper accounts, review-day gate, audit, agent | ✅ Working ([WEB_APP.md](docs/spec/WEB_APP.md); from another PC through an SSH tunnel) |
| Short selling, futures | ⬜ Not built |

**Reproducing the results above takes more than cloning.** Papers, extracted specs and price data are not in this repository. A contract only runs against its approved spec in your own database, and experiment files name data snapshots by download date. Downloaded data may also have been revised. Check NSE's and Upstox's terms before using their data.

## 📖 Documentation

| Topic | File |
|---|---|
| Backtest plan and roadmap | [BACKTEST_PHASE_PLAN.md](docs/planning/BACKTEST_PHASE_PLAN.md) |
| Backtest runs and results | [BACKTEST_RUNS.md](docs/spec/BACKTEST_RUNS.md) |
| Testing protocol | [BACKTEST_RESEARCH.md](docs/spec/BACKTEST_RESEARCH.md) |
| Contract format | [BACKTEST_CONTRACT_SCHEMA.md](docs/spec/BACKTEST_CONTRACT_SCHEMA.md) |
| Engine | [BACKTEST_ENGINE.md](docs/spec/BACKTEST_ENGINE.md) |
| Data | [BACKTEST_DATA.md](docs/spec/BACKTEST_DATA.md) |
| Indian stock data plan | [NSE_DATA_PLAN.md](docs/planning/NSE_DATA_PLAN.md) |
| Paper bot plan and forward exam | [PAPER_BOT_PLAN.md](docs/planning/PAPER_BOT_PLAN.md), [FORWARD_EXAM.md](docs/planning/FORWARD_EXAM.md) |
| Agent runtime: policy, audit, approvals | [AGENT_RUNTIME.md](docs/spec/AGENT_RUNTIME.md) |
| Live prices | [LIVE_PRICES.md](docs/spec/LIVE_PRICES.md) |
| Chart page | [CHARTS.md](docs/spec/CHARTS.md) |
| Web sign-in | [WEB_AUTH.md](docs/spec/WEB_AUTH.md) |
| App pages and the review-day gate | [WEB_APP.md](docs/spec/WEB_APP.md) |
| Strategy spec format | [STRATEGY_SCHEMA.md](docs/spec/STRATEGY_SCHEMA.md) |
| Strategy reviews | [docs/reviews/](docs/reviews/) |

## 📜 License

[MIT](LICENSE). The license covers this repository's code and documents, not the cited papers or the market data, which belong to their owners.

## Hosting

See [docs/spec/DEPLOY_RENDER.md](docs/spec/DEPLOY_RENDER.md) for running it on Render without a terminal.
