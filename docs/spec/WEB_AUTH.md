# Web sign-in (JWT)

**Document:** `docs/spec/WEB_AUTH.md`
**Updated:** 2026-12-12
**Code:**
- `src/quantforge/auth/service.py` (rules)
- `src/quantforge/web/auth.py` (web checks)
- `src/quantforge/cli/commands/auth.py` (users)
- `migrations/versions/006_web_auth.py`

Every page and API of `quantforge serve` needs a sign-in, apart from the sign-in page itself. The server still listens on 127.0.0.1 only. Sign-in matters most for the actions that come next: approving review-day orders, freezing accounts, and starting paid paper extractions.

## Setting up

```bash
alembic upgrade head                 # once: adds migration 006 (users, sessions, sign-in events)
quantforge auth add-user <name>      # asks for the password twice (at least 12 characters)
quantforge serve                     # http://127.0.0.1:8765/ sends you to /signin/, then the app at /app/
```

Users are made from the command line, where passwords are only ever typed at a hidden prompt (never passed as arguments, so they never land in the shell history), or on the sign-up side of the sign-in page.

## Sign-up (added 2026-12-12)

- **On or off:** `allow_signup` in `config/auth.json`. It is on in this checkout. When the setting is missing it is off, and `POST /api/auth/signup` answers 403.
- **Same rules as the command line:** 3-64 characters of `a-z 0-9 . _ -`, a password of at least `min_password_length`, not the username, and no taken names (409).
- **Capped:** at most `signups_per_hour` new web accounts an hour (20 here, my pick; change it in the config). Past that the answer is 429.
- **Same request checks as sign-in:** JSON only, no other site's Origin, at most 10 kB.
- **Then signed in:** a successful sign-up sets the same cookies as sign-in.
- **Logged:** each one is a `user_added` event with the detail `web sign-up`.
- **No email:** accounts have no email column, so the form asks only for a username and the password twice.

## Decisions (owner, 2026-12-10)

| Setting | Value | Where |
|---|---|---|
| Session length | 12 hours | `config/auth.json` `session_hours` |
| Lockout | 5 wrong passwords in a row lock the user for 15 minutes | `max_failed_attempts`, `lock_minutes` |
| Minimum password length | 12 | `min_password_length` |

## How it works

- **Passwords:** stored only as Argon2id hashes (argon2-cffi defaults). A hash is redone at sign-in when those defaults change.
- **Signing in:**
  - A row is added to `web_sessions`.
  - The browser gets a JWT (HS256) naming that row: `sub` (username), `jti` (session id), `csrf`, `iat`, `nbf`, `exp`, `iss`, `aud`.
  - The JWT goes in the `qf_session` cookie, which is HttpOnly, SameSite=Strict and expires after 12 hours.
  - The CSRF value goes in `qf_csrf`, which the page can read.
- **Every request is checked in this order:**
  1. The Host must be 127.0.0.1 or localhost. This stops DNS-rebinding, where a website points its own name at 127.0.0.1.
  2. The JWT must be valid: signature, expiry, issuer and audience, with the algorithm pinned to HS256 (so `alg: none` is refused).
  3. Its session row must exist, not be ended, not be expired, and belong to a user who is not disabled.
- **Ending a session:** sign-out, a password change, `auth end-sessions` and `auth disable` all mark the session row ended. A copied token stops working at once; tests check this.
- **CSRF:** a change (POST, PUT, PATCH or DELETE) sent with the cookie must carry `X-CSRF-Token` equal to the session's CSRF value. Scripts can use `Authorization: Bearer <token>` instead, and those requests need no CSRF token, because browsers never send that header on their own.
- **The sign-in request itself:** must be JSON, must not come from another site's Origin, and must be at most 10 kB.
- **Wrong passwords:** the reply is the same "wrong username or password" for an unknown user, a wrong password or a disabled user, and the same Argon2 work is done in every case. A locked user is told when to try again (HTTP 429), and while locked the password is not even checked.
- **Signing secret:** `auth_data/jwt_secret.key`: 64 random bytes as hex, mode 600, in a mode-700 folder, git-ignored, and never in `.env`. It is made on first use. The server refuses to start if the file can be read by other users. Deleting it signs everyone out.
- **Event log:** `web_auth_events` records every sign-in, failure, lock, refusal, sign-out and user change. It is append-only: a database trigger refuses UPDATE and DELETE. View it with `quantforge auth events`.
- **No SQL echo:** the development SQL echo is turned off for sign-in, so password hashes and session ids never reach a log.
- **Response headers:** every response carries:
  - `Content-Security-Policy`: scripts only from this server, never inline
  - `X-Frame-Options: DENY`
  - `Referrer-Policy: no-referrer`
  - `Cache-Control: no-store`
  - `X-Content-Type-Options: nosniff`
- **No Secure flag:** the cookie cannot have one, because the server speaks plain http on 127.0.0.1. That is acceptable only because it never listens on another address.

## Commands

| Command | Does |
|---|---|
| `auth add-user <name>` | Create a user (password asked twice) |
| `auth passwd <name>` | New password; ends every open session of the user |
| `auth users` | Users, active or locked or disabled, last sign-in, open sessions |
| `auth unlock <name>` | Lift a lockout |
| `auth disable <name>` / `enable <name>` | Stop or allow signing in (disable also ends sessions) |
| `auth end-sessions <name>` | Sign the user out everywhere |
| `auth events [--limit N]` | Recent sign-in events, newest first |

## Routes

| Route | Access |
|---|---|
| `GET /signin/` | Public: the sign-in and sign-up page (`web/signin/`, with its own script and fonts, since inline scripts are refused) |
| `POST /api/auth/login` | Public: `{username, password}`; sets the cookies |
| `POST /api/auth/signup` | Public, refused unless `allow_signup`: `{username, password}`; makes the user and sets the cookies |
| `GET /api/auth/options` | Public: `{signup, min_password_length}`, which the page reads |
| `POST /api/auth/logout` | Signed in, with CSRF; ends the session and clears the cookies |
| `GET /api/auth/me` | Signed in: `{username, expires_at}` |
| Everything else | Signed in. APIs answer 401; pages redirect to `/signin/?next=<page>`, and `next` may only be a path on this server |

## Tests

`tests/auth/test_auth.py` (36 tests) covers:
- hashing, username and password rules
- the lockout, using a clock the test moves
- each way a session ends
- nine forged or tampered tokens
- the append-only trigger and the secret file's permissions
- the host check, cookie flags, CSRF, Bearer tokens, a copied cookie after sign-out, and redirect safety
- the CLI with a hidden prompt
- sign-up: off by default, the command-line rules, cookies and the event, the hourly cap, and the page loading its own script and fonts

**Browser check (2026-12-10),** run against the test database:
- opening the chart page → sign-in → back to the same chart
- a wrong password shows a message
- the session cookie is not readable by JavaScript
- a save with the CSRF token → 200; without it → 403
- sign-out → back to sign-in, and the API then answers 401


## Single sign-on through the central OAuth server (added 2026-12-16)

QuantForge can also sign people in through the separate **oauth-sso-server** project (password, Google or GitHub, with its own two-step verification). QuantForge is then an OpenID Connect *client*: it never sees those passwords.

**Code:** `src/quantforge/web/sso.py` (the two routes and the OIDC client), `AuthService.sign_in_sso / link_sso` (`auth/service.py`), `WebIdentityRecord` + migration `012_web_identities.py`, "GitHub" and "Google" buttons on the sign-in page (they call `/api/auth/sso/start?provider=github|google`; the central server skips its own login page and goes straight to that provider, and with no provider named it shows its login page as before). Tests: `tests/auth/test_sso.py` (a fake central server, no network).

**Turning it on:** register QuantForge on the central server (client with redirect URI `http://127.0.0.1:8765/api/auth/sso/callback`, scopes `openid profile email`), put `SSO_ISSUER`, `SSO_CLIENT_ID`, `SSO_CLIENT_SECRET`, `SSO_REDIRECT_URI` in `.env`, run `alembic upgrade head`, restart `quantforge serve` (it prints "single sign-on through ..."). With any of the four missing the feature is off and nothing changes.

**Flow:** `/api/auth/sso/start` makes `state`, `nonce` and a PKCE verifier, keeps them in a signed 10-minute cookie (`qf_sso`, SameSite=Lax because the person returns by a redirect from another site) and redirects to the central `/oauth/authorize`. `/api/auth/sso/callback` checks the state, swaps the code for tokens (client secret + PKCE verifier), verifies the `id_token` (RS256 signature from the server's published keys, issuer, audience, expiry, nonce), and only then opens a normal QuantForge session (same cookies, same 12 hours).

**Who is who:** an identity is `(issuer, sub)` in `web_identities`. First visit creates a local account (username from the email, an unusable random password, not admin). It is **never** matched to an existing account by email: local emails are unverified, so that would let someone who registered here first with your address take over your sign-in (a 409 "account" error tells the person to sign in with the password and link instead). **Linking:** signed in, open `/api/auth/sso/start?link=1`; that attaches the central account to your current user. Do this once for the owner account so its existing data stays with it.

**Rules kept:** sign-up must be on (`allow_signup`) for new accounts, they count towards `signups_per_hour`, disabled users are refused, the audit log records `sso_login`, `sso_linked` and `user_added` (detail `single sign-on sign-up`).

**Limits:** signing out of QuantForge does not sign out of the central server (the next "single sign-on" click signs straight back in); there is no unlink yet; the first-time email comes from the central server and is shown as given.

**Choosing the account (added 2026-12-16):** `/api/auth/sso/start` sends `prompt=select_account` by default, so someone already signed in at the central server is asked "Continue as <email> / Use a different account" instead of being passed straight through. `?prompt=login` asks for credentials again. Needs a central server that supports `prompt` (restart it after updating).

**Landing after sign-in (fixed 2026-12-16):** the callback does not answer with a 303 redirect but with a small page (meta refresh) that sets the session cookies and then navigates to the target. The session cookie is SameSite=Strict, and a browser withholds a Strict cookie from the request that ends a redirect chain which began on another site (QuantForge -> central server -> Google/GitHub -> back), so after a successful Google/GitHub sign-in the very next request had no session and bounced to the sign-in page. A self-navigating page is a fresh same-site navigation, so the cookie is sent. Test: `test_a_finished_sign_in_is_a_page_not_a_redirect`.
