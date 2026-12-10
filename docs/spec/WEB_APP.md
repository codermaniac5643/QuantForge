# The QuantForge app (web pages)

**Document:** `docs/spec/WEB_APP.md`
**Updated:** 2026-12-11
**Code:** `src/quantforge/web/api.py`, `src/quantforge/web/jobs.py`, `web/app/`, `src/quantforge/backtesting/paper_review.py`
**Design:** `docs/design/` (layout and colours from `App.dc.html`; the page list in [FRONTEND_PAGES.md](../design/FRONTEND_PAGES.md))

```bash
quantforge serve          # http://127.0.0.1:8765/ → sign in → /app/
```

Every page and API needs a sign-in ([WEB_AUTH.md](WEB_AUTH.md)), and every change also needs the CSRF header. The server listens on 127.0.0.1 only. The pages are plain JavaScript modules served by the same server. There is no build step, no inline script, and nothing is loaded from the internet (the fonts are in `web/app/fonts/`, with their licence).

## Pages

| Page | Address | What it shows | What you can do |
|---|---|---|---|
| Pipeline | `#/` | Paper → spec → contract → backtest → paper account columns; total paper money, orders waiting, alerts, data age; what needs attention; all accounts against Nifty 200 | — |
| Papers | `#/papers` | Every paper with its step (imported, downloaded, processed, extracted, under review, approved, rejected) | Import an arXiv id; upload a PDF |
| One paper | `#/papers/<id>` | Its steps, specs and jobs | Download, process (free); extract (**paid**, asks first) |
| Spec | `#/specs/<id>` | Checklist and the full review sheet (rules, formulas, evidence, flags) | Approve (you tick that you compared every formula with the PDF) or reject with notes |
| Strategies | `#/strategies` | Every strategy side by side: start → final capital, CAGR against Nifty 200's, worst drawdown, Sharpe, the four pass marks, its paper account; a growth-of-100 chart of the ticked rows. Each row starts on its newest run | Pick the run per row; tick rows for the chart |
| One strategy | `#/strategies/<id>` | Its paper and spec, what it is made of, sources; the chosen run's capital, pass marks and figures against Nifty 200 held from the same capital, with the curve; all its runs; its paper account and forward-exam checkpoints; the rules file, read only | Pick a run |
| Backtests | `#/backtests`, `#/backtests/<run>` | Every run: each case's first-day value, final capital, CAGR, worst drawdown; the curve and `report.md` | — |
| Contract | `#/contracts/<name>` | The contract JSON, read only | — |
| Paper trading | `#/accounts`, `#/accounts/<id>` | Value, return, gap to Nifty 200, holdings with live prices, every fill (each links to its chart), notes, review decisions, settings | Freeze or unfreeze, with a reason |
| Review day | `#/reviews` | Each account's waiting list: sell, trim, buy, add or keep per share, the totals, the fill day and the deadline; the agent's open requests | Approve the list; reject it (freezes the account); approve or reject the agent's requests |
| Audit log | `#/audit` | Agent and owner tool calls, sign-in events; searchable | — |
| System | `#/system` | Price and chart data dates, newest live price, Upstox token age, agent spend, weekday holidays ahead | — |
| Charts | `/charts/` | The white chart page ([CHARTS.md](CHARTS.md)) | — |

The right-hand panel holds the agent: today's note, waiting review lists and requests, and the chat. Each chat message is a model call and counts against the agent's daily limit.

The pass marks come from `backtesting/research.py` (`score`), the same calculation `quantforge backtest evaluate` writes into `evaluation.md`. They use the run's main case and the testing protocol for its currency; a run whose currency has no protocol (the US Century reproduction) says so instead of showing marks.

## Using it from another computer

The server only ever listens on 127.0.0.1, and its cookie has no Secure flag, so it must not be opened to the network directly. Reach it through an SSH tunnel instead: the traffic is encrypted, and to the server the other computer looks like this Mac.

1. **On this Mac, once:** System Settings → General → Sharing → turn on **Remote Login**, and under its (i) allow only your own user. Keep the Mac awake (System Settings → Energy) while you use it.
2. **On this Mac:** `quantforge serve --no-browser`. It prints the exact tunnel command.
3. **On the other computer** (macOS, Linux, or Windows 10/11 in PowerShell; all have `ssh`):
   ```bash
   ssh -N -L 8765:127.0.0.1:8765 kushalkr@Kushals-Mac-mini.local
   ```
   Leave it open, then browse to `http://localhost:8765/` there and sign in as usual. Close the tunnel with Ctrl+C.
4. If the name does not resolve, use the Mac's address on your network instead of `Kushals-Mac-mini.local` (System Settings → Wi-Fi or Network → Details). Away from home, the same command works over a private network such as Tailscale; do not forward port 22 on your router.

The host check accepts `localhost` and `127.0.0.1` on any port, so `-L 9000:127.0.0.1:8765` and `http://localhost:9000/` work too. SSH keys (`ssh-copy-id`) save typing the Mac's password each time.

## How each change is made

Nothing in the browser edits strategy rules, the agent's policy, a ledger's history, or places an order.

| Change | Path |
|---|---|
| Freeze or unfreeze an account | the agent runtime as role `owner`, named by the signed-in user: policy-checked and written to `agent_audit_log` |
| Approve or reject an agent request | the runtime's owner approval, audited |
| Approve a review list | `paper_review.decide`: one entry appended to `<account>/reviews.json` |
| Reject a review list | first the audited `freeze_account` call; only if it ran is the rejection recorded |
| Import, download, process, extract a paper | the same `quantforge` commands as the terminal, as background jobs |
| Approve or reject a spec | `quantforge strategy review approve|reject --reviewer <signed-in user>` |

**Jobs** (`web/jobs.py`) run one at a time in a child process with an argument list (never a shell) and a 30-minute limit. Their output is kept in memory: restarting the server forgets the job list, never the work. An uploaded PDF is saved under a name the server picks, then `research ingest --process` copies it into the library and the upload is deleted. Only files starting `%PDF-`, up to 50 MB, are accepted. Extraction refuses to start unless the request says the paid run was confirmed.

## The review-day gate

On a review day the engine decides each account's new holdings at the close; they fill at the next trading day's open. The decision is saved in the ledger as `waiting: {decided, orders}` (each order: a share and its target value; 0 means sell everything).

- `quantforge backtest paper update` **does not advance** an account whose list waits for a decision. It prints `WAITING for your decision`.
- **Approve** (page or `quantforge backtest paper review approve <account> --by <name>`): the next update records the fills at the open.
- **Reject** (page or `... review reject <account> --by <name> --note <why>`): the account is frozen through the audited owner runtime, then the rejection is recorded. Nothing fills until you unfreeze.
- A decision is final: a second decision for the same list is refused. Only a person decides; `--by agent` is refused.
- A decision made at or after 09:15 IST on the fill day is marked **late**. It is still accepted, and the fills are still recorded at that day's open, which a live account could no longer get.

These rules (reject freezes; late is recorded, not refused) were chosen while building the gate and can be changed.

## Tests

`tests/web/test_api.py` (sign-in and CSRF on every route, the gate, owner calls, paid-extraction confirmation, arXiv and PDF checks, per-case backtest summaries, jobs) and `tests/backtesting/test_paper_review.py` (orders, decisions, late, the update gate, the review commands).
