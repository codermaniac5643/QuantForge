# Deploying QuantForge on Render

**Document:** `docs/spec/DEPLOY_RENDER.md`
**Updated:** 2026-12-12

The hosted copy runs by itself: the server runs the morning update, starts the live-price
feed at 08:55 IST on trading days and stops it after the close. No terminal is needed after setup.

## What is in the repo

| File | Job |
|---|---|
| `Dockerfile` | Builds the web app, then the Python service |
| `deploy/start.sh` | Links data folders into the disk, runs migrations, starts `quantforge serve` |
| `render.yaml` | Blueprint: web service, 10 GB disk at `/data`, Postgres |
| `config/scheduler.json` | Times of the morning update and the feed |

## One-time setup

1. Push the repo, create a Blueprint from `render.yaml` (a disk needs a paid plan).
2. In the dashboard set the secrets: `OPENROUTER_API_KEY`, `OPENAI_API_KEY`, `UPSTOX_API_KEY`,
   `UPSTOX_API_SECRET`, `UPSTOX_REDIRECT_URI` (`https://<your host>/prices/callback`),
   `QUANTFORGE_ADMIN_USER`, `QUANTFORGE_ADMIN_PASSWORD`.
3. Register the same redirect URI in the Upstox developer app.
4. Copy the data onto the disk (shell or `rsync` over SSH): `market_data` (about 2.1 GB),
   `paper_accounts`, `research_library`, `backtest_results`. They are git-ignored, so they are not in the image.
5. Copy the database: `pg_dump` the local one and restore it into the Render database, so papers,
   accounts and the audit log come across.
6. Start. The first user is made from the admin variables only when no user exists. Remove
   `QUANTFORGE_ADMIN_PASSWORD` afterwards.

## Every trading day

Upstox tokens end each morning, and Upstox needs a person to approve a login. Open **System** and
press **Connect Upstox** once; the feed then starts and stops on its own. Until you do, the page
says "waiting for you to connect Upstox".

## Known limits

- Muhurat (special evening) sessions are not handled.
- The holiday list comes from Upstox through `paper update`; check it for 2027.
- Without the disk, data is lost on every deploy.
