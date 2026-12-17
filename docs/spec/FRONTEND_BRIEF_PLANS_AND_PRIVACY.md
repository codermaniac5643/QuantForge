# Brief for the frontend agent: plans, private data and API keys

**Document:** `docs/spec/FRONTEND_BRIEF_PLANS_AND_PRIVACY.md`
**Updated:** 2026-12-13
**Audience:** the agent that designs and builds the web app. The backend is finished and tested; nothing here needs a backend change. Design and build the screens.

## What changed in one paragraph

QuantForge is now multi-user. Every person has **private data**: papers, specs, jobs, paper accounts, backtests, the agent's notes and chat are theirs alone, and nobody else's. There are three plans, **Free, Pro and Premium**. Free people get **2 paid extractions in total**, with no agent chat and no live prices. Pro and Premium get the agent chat and live prices. Nobody needs to bring an API key any more (the platform pays within the plan), but people **may** add their own keys; runs on their own key are not limited.

## What the person sees: the rules

| | Free | Pro | Premium |
|---|---|---|---|
| Price per month | ₹0 | ₹299 | ₹599 |
| Price per year (25% off) | ₹0 | ₹2,691 (saves ₹897) | ₹5,391 (saves ₹1,797) |
| Paid extractions | 2 in total, ever | no limit set | no limit set |
| Agent (chat, daily note, approvals, spend) | no | yes | yes |
| Live prices and the Upstox login | no | yes | yes |
| Their own private data | yes | yes | yes |
| Their own API keys (optional) | yes | yes | yes |

- **Pro and Premium are identical in features today.** The owner has not yet said what Premium adds. Do not invent a difference; show the price and the same features, and leave room to add rows later. The catalogue endpoint is the source of truth, so a later change needs no UI work.
- **Prices come from the server.** Never hard-code a rupee amount in the UI; read `/api/plans`.
- **Yearly = twelve months less 25%.** The server sends `yearly`, `yearly_saves` and `yearly_discount_percent`.
- **Nothing charges anyone yet.** There is no checkout. A plan is set by the owner with `quantforge auth set-plan <user> pro|premium --period monthly|yearly`. Design the upgrade button so that today it leads to a clear "Payment is coming soon, ask the owner" state, and so a checkout can be plugged in later. Do **not** build any control that changes a plan by itself.
- **The owner account** (the first user) is never limited. `/api/me/plan` returns `is_owner: true` and the label "Owner". Show it as "Owner", with no upgrade prompts.

## New and changed API

All routes need sign-in and the CSRF header on changes, except `/api/plans`, which is public (a pricing page can load before sign-up).

### `GET /api/plans` (public)
```json
{"currency": "INR", "yearly_discount_percent": 25,
 "plans": [
  {"plan": "free", "label": "Free", "currency": "INR", "monthly": 0, "yearly": 0, "yearly_saves": 0,
   "yearly_discount_percent": 0, "extractions": {"limit": 2, "per": "day"}, "agent_chat": false, "live_prices": false},
  {"plan": "pro", "label": "Pro", "currency": "INR", "monthly": 299, "yearly": 2691, "yearly_saves": 897,
   "yearly_discount_percent": 25, "extractions": {"limit": null, "per": "month"}, "agent_chat": true, "live_prices": true},
  {"plan": "premium", "label": "Premium", "monthly": 599, "yearly": 5391, "yearly_saves": 1797, "...": "same shape"}]}
```
`limit: null` means no limit. `per` is `day`, `month` or `lifetime`. Free is 2 a day; a day runs midnight to midnight India time (IST). Extraction objects and
the `limit_reached` error carry `resets_at` (ISO time with offset, for `day`; null otherwise): say "back at 12:00 am IST" or similar.

### `GET /api/me/plan`
```json
{"plan": "free", "period": null, "expires_at": null, "expired": false, "is_owner": false, "label": "Free",
 "extractions": {"limit": 2, "per": "day", "used": 1, "left": 1, "resets_at": "2026-12-16T00:00:00+05:30"},
 "agent_chat": false, "live_prices": false,
 "price": {"currency": "INR", "monthly": 0, "yearly": 0}}
```
`period` is `monthly` or `yearly` on a paid plan; `expires_at` is an ISO time. A plan that has run out reports `plan: "free"` with `expired: true`, so you can say "Your Pro plan ended on …".

### `GET /api/me/keys`, `PUT /api/me/keys/{provider}`, `DELETE /api/me/keys/{provider}`
`provider` is `openai` or `openrouter`. `PUT` takes `{"key": "..."}`.
```json
{"hosted": true, "keys": [
  {"provider": "openai", "label": "OpenAI", "saved": true, "last4": "1234", "updated_at": "2026-12-13T08:00:00+00:00"},
  {"provider": "openrouter", "label": "OpenRouter", "saved": false, "last4": null, "updated_at": null}]}
```
- A key is **never** sent back. Show "Saved, ends 1234" and a Remove button. The input should be a password-type field that is cleared after saving.
- Say plainly: **optional**. "Add your own key to run extractions on your own account, without using your plan's allowance."
- Errors: `400` `{"detail": "that does not look like an API key: ..."}`.

## The error contract (important: `detail` is now sometimes an object)

When the plan stops a request, `detail` is an **object**, not a string. Check `typeof detail === 'object'` before showing it.

**403, a feature the plan does not include** (agent, live prices):
```json
{"detail": {"code": "upgrade_required", "feature": "agent_chat", "needed_plan": "pro",
            "message": "agent chat is part of the Pro plan"}}
```
`feature` is `agent_chat` or `live_prices`.

**402, an allowance used up** (paid extraction):
```json
{"detail": {"code": "limit_reached", "feature": "extractions", "limit": 2, "used": 2, "per": "day", "resets_at": "2026-12-16T00:00:00+05:30",
            "needed_plan": "pro", "message": "the free plan includes 2 extractions a day; you have used them"}}
```
Handle both in one place (the API wrapper) and show the same upgrade prompt: what they hit, what Pro gives, and the price from `/api/plans`.

Which routes return them:
- `POST /api/papers/{id}/extract` → `402 limit_reached` once the allowance is gone. A **failed** extraction is not counted, so `used` goes back down.
- `GET /api/agent/note`, `/api/agent/spend`, `/api/agent/approvals`, `POST /api/agent/chat`, and the agent approve/reject routes → `403 upgrade_required` for Free.
- `POST /api/prices/login` (Connect Upstox) → `403 upgrade_required` for Free.

## Sign-up and sign-in (changed 2026-12-13)

- **Sign-up needs an email.** `POST /api/auth/signup` takes `{"username", "email", "password"}`. A missing, blank or
  malformed email is `400` ("an email address is needed to create an account"); an address already used is `409`.
  The address is stored in lower case, one account per address.
- **Sign-in takes either.** `POST /api/auth/login` takes `{"username": "...", "password": "..."}` where `username` may be the
  username **or** the email, or `{"email": "...", "password": "..."}`. A wrong password by email counts toward the same lock as
  by username. The failure message stays "wrong username or password".
- `GET /api/auth/me` returns `"email"` (null for an account made in the terminal, such as the owner's first account).
- The sign-in page in `web/signin` already has these fields; if you rebuild it, keep them.

## Admin (added 2026-12-13)

- `GET /api/auth/me` and `GET /api/me/plan` now carry `"is_admin"`; for an admin the plan label is `"Admin"` and every
  feature is open with `limit: null`.
- Admin-only routes (others get `403 {"code":"admin_required"}`): `GET /api/admin/users`,
  `PUT /api/admin/users/{u}/plan` (`{"plan","period"}`), `DELETE /api/admin/users/{u}/plan`,
  `POST /api/admin/users/{u}/disable`, `POST /api/admin/users/{u}/enable`. An admin cannot disable themselves.
- Show an Admin page (people table with plan, email, status and actions) only when `is_admin` is true.
- Read-only look at a person's library: `GET /api/admin/users/{u}/papers` (`{username, plan, papers[]}`, same paper shape as
  `/api/papers`), `GET /api/admin/papers/{id}` (adds `owner`), `GET /api/admin/specs/{id}` (same review sheet as
  `/api/specs/{id}`). Make the people table rows open this. No buttons that extract, approve or reject on these screens.
- Admins still cannot see anyone's accounts, API keys, chats or agent records.

## Other changes you will notice

- **`GET /api/system`** has new fields: `live_prices_included` (boolean). For a Free person `live_prices` is `0`, `live_newest` is `null`, `upstox_token_saved_at` is `null`, `upstox_web_login` is `false` and `scheduler` is `null`. Only the owner sees `scheduler`.
- **Account pages** (`/api/accounts/{id}`) leave out live prices (`live` and `live_value` are `null` on every holding) for Free.
- **Everything else is the same shape**, but now holds only the signed-in person's own data. A new person starts with an **empty** app: no papers, no accounts, no backtests, no strategies. Design real empty states for every list page and the Overview (the first thing to offer is "Import a paper"). An id that belongs to someone else answers `404`, exactly as if it did not exist.
- **`GET /api/audit`** shows only the person's own sign-in history and agent records.
- **`GET /api/jobs`** lists only the person's own jobs.

## Screens to design

1. **Pricing / Plans page.** Three plans from `/api/plans`, a monthly / yearly switch that shows the yearly price and the saving (₹897 and ₹1,797), the current plan marked, an honest "Payment is coming soon" action. Public: it can sit before sign-in.
2. **Your plan** (in the account menu or Settings): the plan, when it ends, the extractions meter ("1 of 2 used"), and what the plan includes.
3. **Settings, API keys** (optional keys): the two providers, saved state, add and remove.
4. **Upgrade prompt**, one reusable component driven by the two error shapes above. Also use it for locked navigation: for a Free person, show the Agent and live-price areas as visible but locked, with what unlocks them (the product principle is that every feature is visible). Do not hide them.
5. **Extraction confirm dialog**: before a paid extraction on Free, say how many are left ("This uses 1 of your 2 free extractions"). On a person's own key, say it is on their own account.
6. **Overview and list pages: empty states** for a new person (see above).
7. **Navigation**: Agent and live prices stay in the menu for everyone; they show a lock for Free.

## Things the UI must not do

- Never show or store an API key after it is saved; never put one in a URL.
- Never offer a way to change a plan from the browser.
- Never assume `detail` is a string.
- Never show another person's data; if a request returns `404`, treat it as missing.
- Never call simulated or replay history live trading.

## Open questions for the owner (do not decide these in the UI)

- What does **Premium** add over Pro?
- Do Pro and Premium have an extraction limit per month? Today they have none.
- When payment is connected, which provider, and does a plan renew by itself?
