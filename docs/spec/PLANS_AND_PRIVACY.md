> **2026-12-25:** the plans, prices, limits and upgrade prompts described in this file were removed (branch `remove-plans`, one commit, `git revert` brings them back). The private-workspace and privacy parts still apply.

# Plans and private data (backend)

**Document:** `docs/spec/PLANS_AND_PRIVACY.md`
**Updated:** 2026-12-13
**For the frontend:** see `docs/spec/FRONTEND_BRIEF_PLANS_AND_PRIVACY.md`.

## Plans

`config/plans.json` holds the plans: Free (₹0), Pro (₹299 a month), Premium (₹599 a month), and the yearly discount
(25%: twelve months less a quarter, so ₹2,691 and ₹5,391). Each plan sets `extractions` (a limit, per `day`, `month` or `lifetime`;
`null` is no limit), `agent_chat` and `live_prices`.

| | Free | Pro | Premium |
|---|---|---|---|
| Paid extractions | 2 a day (midnight to midnight, India time) | none set | none set |
| Agent (chat, note, approvals) | no | yes | yes |
| Live prices and Upstox login | no | yes | yes |

- Who is on what: table `user_plans`; no row is Free; a row past `expires_at` is Free again. A month is 31 days, a year 365.
- A plan is set by `quantforge auth set-plan <user> pro|premium --period monthly|yearly`, ended by `end-plan`, listed by
  `plans`. The payment step, when it exists, calls `PlanService.activate(...)`, the only door. Only an admin can change a plan from the web (`/api/admin/users/{u}/plan`); an ordinary person cannot.
- The owner account is never limited (`is_owner`).
- Quota counting: `usage_events`. A count is taken when an extraction starts and given back if the run fails.
- A person's own provider key (`/api/me/keys`) means the run is on their account, so it is not counted.
- Open for the owner: what Premium adds; a monthly extraction limit for Pro and Premium.

## Private data

No person sees another person's data. How:

- **The owner account** (`QUANTFORGE_WORKSPACE_OWNER`, else the first user created) keeps working in the project folder, so
  everything that existed before sign-up stays where it is. Existing papers and approvals were given to the first user by
  migration 008; existing audit rows stay `NULL`, which always means the owner account (the log is append-only).
- **Everyone else** gets `workspaces/<name>/` (git-ignored), made on first use: their own `paper_accounts`, `backtest_*`,
  `research_library`, `agent_*`, `prices_data`, `logs`, `outputs` and `docs/reviews`, with links to the two shared, public
  parts: `config/` and `market_data/` (market prices).
- **Commands** started from the page run inside the person's folder (every path in the project is relative to it) and with
  `QUANTFORGE_OWNER=<name>`. `PaperRepository` reads that name: new papers get it, lookups and duplicate checks stay inside
  that library, so two people may each hold the same arXiv paper (unique per owner, migration 008).
- **The API** reads each person's backend through `_Scoped`, which looks the signed-in name up on every request and fails
  with 401 if there is none. Papers, specs, jobs, audit rows and agent approvals are filtered by owner; someone else's id is a 404.
- **The agent** is built per person: their accounts, their own audit rows (`owner` column), their own daily spend limit.
- **Charts**: trades, accounts, watchlists and saved exports come from the person's folder. Prices are shared.
- **The morning update** runs once per person's folder; the daily note only for plans with the agent; the one price feed
  runs on the Upstox login of a person whose plan includes live prices. Market prices are public data shared by everyone.

## Tests

`tests/web/test_api.py` (plans, limits, refunds, privacy across papers, specs, jobs, accounts, audit, the Upstox gate),
`tests/web/test_scheduler.py` (per-person updates, the note, the feed). Tests set `QUANTFORGE_WORKSPACE_OWNER=tester` so they
never make folders in the project.


## Admin role (2026-12-13)

An admin has every feature of the top plan with no limits, and can see the list of people (name, email, plan, disabled),
set or end a plan, and disable or enable an account. An admin can also look, read-only, at any person's papers, their extracted specs and their plan, to see what real
papers need from the backtest (`/api/admin/users/{u}/papers`, `/api/admin/papers/{id}`, `/api/admin/specs/{id}`). An admin
cannot read anyone's accounts, API keys, chats or agent records, and cannot extract or approve for them. The first account is made admin by migration 010; grant more with
`quantforge auth make-admin <name>`, take away with `remove-admin`. The last admin cannot be removed.
