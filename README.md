# Swellchart

A web app for a small invite-only group of traders. It keeps a ledger of open price gaps,
generates competing Elliott Wave counts across timeframes, and turns each count into a trade plan
whose stop sits at the price that invalidates the count. It suggests and alerts; it never places
orders. The analysis is shared; each user's settings, plans, journal and alerts are their own.

- Design: [docs/technical-specification.md](docs/technical-specification.md)
- Assumptions and decisions: [docs/decisions.md](docs/decisions.md)

## Layout

| Path | What | Deployed to |
| --- | --- | --- |
| `backend/` | Python 3.12 package `swellchart`: FastAPI app, APScheduler worker, engines | Railway (api, worker) |
| `web/` | React, TypeScript, Vite, Tailwind, shadcn/ui, Lightweight Charts, Storybook | Vercel |
| `supabase/` | Supabase CLI project: config and SQL migrations | Supabase |
| `docs/` | Specification and decision log | |

The engine modules follow the spec's sections and milestones: `data` (M1), `gaps` (M2), `swings`
(M3), `waves` (M4, M5), `planner` and `alerts` (M6), `backtest` (M7), `copilot` (M8), and after
v1 `account`, the read-only Bybit account sync (M9). The live
worker and the backtester share one pipeline, `swellchart.pipeline`.

## Local development

Requirements: [uv](https://docs.astral.sh/uv/), Node 24 with corepack (pnpm), Docker, and the
[Supabase CLI](https://supabase.com/docs/guides/local-development/cli/getting-started).

```sh
# 1. Supabase (Postgres, Auth, Realtime, Storage) with the migrations applied
supabase start
supabase status            # prints the anon key, service role key and URLs

# 2. Backend
cp .env.example .env       # fill in the keys from `supabase status`; set SUPABASE_JWT_SECRET
                           # too if local tokens are signed with HS256
cd backend && uv sync

# 3. Create yourself as the first admin (sign-ups are disabled). It prints a one-time password.
uv run swellchart-admin invite you@example.com --admin

uv run swellchart-api      # http://localhost:8000, docs at /docs
uv run swellchart-worker

# 4. Web app
cd ../web && cp .env.example .env.local   # fill in VITE_SUPABASE_ANON_KEY
corepack pnpm install
corepack pnpm dev          # http://localhost:5173; the first sign-in enrolls TOTP and
                           # replaces the one-time password
corepack pnpm storybook    # http://localhost:6006
```

To run the API and worker in containers instead, use `docker compose up --build` after
`supabase start`. Stop everything afterwards with `docker compose down` and `supabase stop`.

## Users

Swellchart is invite-only. Market data and the analysis (gaps, swings, wave counts, analysis
settings) are shared; each user's risk settings, plans, journal, alerts, Telegram link, copilot
chats and Bybit key are their own. An admin manages members, from a terminal with the same
environment as the API (for production, the Railway variables):

```sh
cd backend
uv run swellchart-admin invite friend@example.com --name "Friend"   # prints a one-time password
uv run swellchart-admin list
uv run swellchart-admin reset <user id>    # lost password or phone: new one-time password, TOTP removed
uv run swellchart-admin remove <user id>   # deletes the account and all of its personal data
```

Pass the one-time password on privately (not by email). At first sign-in the user enrolls an
authenticator app and chooses their own password; until then the API answers only `/me` and the
call that confirms the new password. The same actions are on the API under `/admin/users`, for
traders only: admins are reset or removed with this command.

## Market data

The worker (`uv run swellchart-worker`, needs `DATABASE_URL`) polls the exchanges' public endpoints,
no keys: closed 1m bars of Binance BTCUSDT spot and Bybit BTCUSDT perpetual every minute, Bybit's
mark price and current funding every minute, funding settlements hourly and risk-limit tiers daily.
Bars are validated, stored and resampled; each closed (or revised) 15m to 1w bar of a watched
instrument then runs `pipeline.run_bar_close`. Run exactly one worker replica.

History comes from `swellchart-data`, from a terminal with the environment's `DATABASE_URL`:

```sh
cd backend
uv run swellchart-data check              # latest bar, mark price, funding and tiers; no database
uv run swellchart-data backfill           # Bitstamp, Binance, Bybit; resumes where it stopped
uv run swellchart-data backfill BTCUSDT@binance-spot --start 2026-12-01 [--restart] [--only bars|funding|tiers]
uv run swellchart-data repair BTCUSDT@binance-spot --start 2026-01-01   # missing minutes, older than 72 h; rebuilds the 15m-1w bars, dispatches nothing to the pipeline
uv run swellchart-data status
```

Run the first full backfill once per environment (one to two hours; until the archive job exists, about
1 to 1.5 GB of 1m bars stay in Postgres). Run the worker in a European region: Binance refuses US
addresses (HTTP 451; set `BINANCE_API_URL=https://data-api.binance.vision` if only Binance fails) and
Bybit reportedly does too. Check with `swellchart-data check` after deploying.

## Checks

The same checks run in CI (`.github/workflows/ci.yml`):

```sh
(cd backend && uv run ruff format --check . && uv run ruff check . && uv run mypy src tests && uv run pytest)
(cd web && corepack pnpm format:check && corepack pnpm lint --deny-warnings && corepack pnpm typecheck \
  && corepack pnpm test && corepack pnpm build && corepack pnpm build-storybook --quiet)
(cd web && corepack pnpm visual:docker)   # screenshots, in the Playwright image CI uses (Docker)
supabase db start && supabase db lint --schema public,private --level warning --fail-on error
```

The repository tests (`backend/tests/test_data_store_pg.py`, `test_crypto_store_pg.py`) need a database and are skipped
without one. With `supabase db start` running, and the pgTAP tests alongside:

```sh
supabase test db
(cd backend && SWELLCHART_TEST_DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:54322/postgres \
  uv run pytest tests/test_data_store_pg.py tests/test_crypto_store_pg.py)
```

## Visual tests

Playwright takes screenshots of the Storybook stories (the app shell at phone, tablet and desktop widths,
the loading, empty and error states, the notification tray, a bottom sheet), in both themes and once in
the colour-blind palette. The stories need no API or sign-in. The baselines are in
`web/visual/__screenshots__`.

- Baselines are made only inside the Playwright image that CI uses, so the pixels match:
  `cd web && corepack pnpm visual:update` (needs Docker; builds Storybook, runs `--workers=2`).
  Review every changed PNG before committing it.
- `corepack pnpm visual:docker` checks against the baselines in that image. CI runs the same in its
  `visual` job; when it fails, the job uploads a `playwright-report` artifact with the differences.
- Always `--workers=2`: the machines are small.

## Schema changes

Add a migration with `supabase migration new <name>`, apply it locally with `supabase db reset`, and
keep `backend/src/swellchart/domain.py` in step with any changed check constraint. Push to the hosted
project with `supabase db push`.
