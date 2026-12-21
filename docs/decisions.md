# Decisions and assumptions

The spec asks for every assumption to be logged here (see `technical-specification.md`, Overview).
Newest first. Each entry says what was decided, why, and what would change it.

## 2026-12-21 · Bybit account integration

- **Decided by the owner:** Bybit is the trading exchange. After v1, Swellchart syncs the Bybit
  account read-only (equity, positions, executions, fee tier). It still never places orders, so the
  spec's "suggest and alert only" decision is unchanged. The spec has a new section, Bybit account
  sync, and a new milestone, M9, after v1.
- **Only the worker holds the key.** The names `BYBIT_API_KEY` and `BYBIT_API_SECRET` are reserved
  for the worker's Railway variables. They are not in `env.py` or `.env.example` yet: they arrive with
  M9, so nothing reads a key before the read-only check exists.
- **Skeleton changes now:** a `swellchart.account` module slot, and the setting
  `risk.equity_source`. Its only value is `manual` until M9 adds `bybit`, so the API cannot accept
  a source it cannot honour.
- **No tables yet.** The tables in the spec (`exchange_account`, `account_snapshot`, `position`,
  `execution`) and the `account` event type come as an M9 migration, so the schema holds nothing
  unused until then.
- **Decided by the owner:** the sync reads the owner's main Bybit account, which trades in isolated
  margin mode, matching the plans. If the account's margin mode is ever not isolated, the app warns
  and alerts instead of comparing liquidation prices. Since it is the main account, its equity may
  include holdings not meant for trading, so the equity source stays the owner's choice in
  Settings, and the Bybit figure is shown beside the manual one. The withdraw-permission check
  matters most here: a key on the main account is the one that could move funds.
- **Consequences of the main account** (from review):
  - IP binding is required, not optional, so M9 needs a static outbound IP on Railway.
  - The sync reads linear positions, orders and fills for every symbol. Only positions on a plan's
    instrument get plan warnings, journal matching and the default stop alert; all positions count
    in the portfolio guard.
  - The sync checks that the account is a unified trading account (`unifiedMarginStatus` 3 to 6),
    which the spec now assumes rather than lists as decided.
  - In isolated mode Bybit's account-wide wallet fields don't apply, so available balance and margin
    in use are stored per coin; equity still comes from `totalEquity`.
  - A position with auto-add margin on can lose more than its margin; without a stop the guard
    treats it as unlimited risk.
- **Design impact for the M0 mockups:** Settings needs space for the account connection (status,
  key checks, expiry, equity source), the chart for an open position's entry and liquidation
  lines, and the plan card for position warnings. These can be shown as later states in the
  mockups.

## 2026-12-21 · M0 skeleton

### Repository and tooling

- **One repository, three parts.** `backend/` is the Python package for the API, worker and engines;
  `web/` is the React app; `supabase/` is the Supabase CLI project with the migrations. Vercel builds
  `web/`, and Railway builds `backend/` once and runs it as two services.
- **Package managers: uv and pnpm.** uv pins Python 3.12 (the spec's version) and locks the
  dependencies; pnpm is pinned through `packageManager` in `web/package.json`.
- **Linters.** Python: ruff (format and lint) and mypy in strict mode. Web: oxlint (the default in the
  Vite template, and much faster than ESLint), Prettier, and TypeScript 7.
- **CI** runs on GitHub Actions with three jobs: backend, web, and database. The database job applies
  every migration to a fresh Postgres, then lints the `public` and `private` schemas. Extensions are
  left out because pg_partman's own functions produce false errors.
- **Deployment config is in the repo, but the projects themselves are not created yet.** Railway: set
  each service's root directory to `backend` and its config file to `/backend/railway.api.json` or
  `/backend/railway.worker.json`; the Dockerfile path inside them is relative to `backend`. Vercel uses `web/vercel.json` with root directory `web`. Creating the Vercel, Railway and
  Supabase projects needs the owner's accounts, so it is left to the owner.

### Settings

- **Defaults live only in code** (`backend/src/swellchart/settings.py`). The `settings` table stores
  just the owner's overrides, and `PUT /settings` saves only the values that differ from the defaults.
  As a result, a default the owner never touched follows the code when the backtester retunes it.
- **Settings the spec implies but does not give a value for**, with the defaults chosen here:
  - FVG age limit before hiding: 500 bars on 15m and 1h, 300 on 4h, 200 on 1d.
  - Alert time zone: UTC, until the owner sets theirs. Quiet hours are off.
  - Opposing-scenario confidence limit: 0.5 (from the plan filters).
  - Portfolio risk warning: 5% (from Portfolio guard).
  - Seed match tolerance: 0.5%.
  - Copilot model: `claude-opus-5-5`.
  - Daily brief: off, at 08:00 once it is switched on.
- **`risk_per_trade_cap` cannot be set above 2%.** The spec calls 2% a hard cap, so the model rejects
  any higher value, not just a higher risk per trade.

### Database

- **Enumerations are text columns with check constraints**, not Postgres enum types, so adding a
  value is a one-line migration. They match `swellchart/domain.py`.
- **Prices are `double precision`.** Analysis does not need exact decimals, and floats are faster.
  Revisit this if the journal ever has to reconcile exact fills.
- **Session schedules are three tables.** The spec lists `session_profile` with its break windows.
  It is split into `session_profile` (one row per schedule), `session_window` (dated weekly breaks,
  one row each) and `session_holiday` (dated exceptions). This keeps "store windows as dated config"
  in plain rows instead of JSON.
- **Candles.** The primary key is `(instrument_id, tf, ts_open)`, and `contract_symbol` records which
  contract a continuous bar came from. Each contract of a future can also be its own `instrument`.
  An extra timeframe, `1d_session`, holds CME's session-aligned daily bars.
  - Partitions are monthly, managed by pg_partman, and start at 2011-08-01 so that Bitstamp's daily
    history has a place.
  - pg_cron runs `partman.run_maintenance_proc()` every hour to keep three months of partitions
    ready ahead of time.
  - Each partition holds every timeframe, so the 90-day limit on 1m bars has to be a delete job in M1.
    It cannot be a partition drop.
- **Fields added to the spec's tables:**
  - `gap`: `max_excursion` (the spec asks for it under Fill tracking), `hidden` (for old FVGs),
    `session_break_id`, and `created_at`. Direction and zone may be null only on seed rows.
  - `pivot`: `sensitivity` (coarse, medium, fine) plus the `threshold` it ran with. A provisional
    extreme has `confirmed_at` null.
  - `trade_plan`: points at the exact snapshot it came from (`scenario_id`, `scenario_as_of`), and
    adds `counter_trend`, `funding_estimate_usd` and `warnings`.
  - `alert`: a `dedupe_key`, for the 30-minute dedupe window.
- **Scenario snapshots** have the primary key `(id, as_of)`. The `scenario_latest` view returns the
  newest snapshot of each scenario.
- **Plan statuses** are proposed, armed, taken, dismissed, expired and closed. The spec uses "armed"
  and "taken" but gives no full list.
- **Reference data is not loaded yet.** Instruments, session windows and the seed gaps arrive in M1
  and M2, once tick sizes and CME hours are checked against the venues (spec: Domain facts 2). The
  seed list is already in `backend/src/swellchart/gaps/seed.py`.

### Access and authentication

- **Row-level security is on for every table, and only one policy exists: the owner may read
  `event`, with a TOTP-verified (`aal2`) session.** That policy is what Supabase Realtime needs. The Data API exposes nothing else
  (`auto_expose_new_tables` is off and all privileges are revoked). The API and worker connect
  directly to Postgres and bypass RLS.
- **The owner** is one row in `private.app_owner`, checked by `private.is_owner()`. The API reads the
  same user id from `OWNER_USER_ID`. Supabase sign-ups are off.
- **API tokens.** The API accepts tokens signed with Supabase's asymmetric keys (ES256, RS256 or
  EdDSA, fetched from the project's JWKS endpoint), and HS256 only when a legacy secret is
  configured. It checks the audience and issuer, the owner's user id, and that the session is
  TOTP-verified (`aal2`). Turning `REQUIRE_MFA` off skips only that last check.
- **First sign-in enrolls TOTP.** If the owner has no authenticator yet, the sign-in screen enrolls
  one, so no separate setup step is needed.
- **Endpoints that are not built yet answer 501**, naming the milestone that delivers them. They
  still require sign-in. `/settings` and `/health` work now.

### Web app

- **Router:** React Router, with every screen loaded on demand (the spec names no router).
- **shadcn/ui:** the `radix-nova` preset on Radix primitives, which brings in shadcn's `cn` package.
  The spec's `accent` token (selection, focus, primary actions) is shadcn's `--primary` and `--ring`;
  shadcn's own `--accent` is the quiet hover surface.
- **Theme and palette:** the `.dark` class on `<html>` (dark is the default) and
  `data-palette="colorblind"`. Both are saved in local storage.
- **Draft tokens.** The colour values are drafts, to be approved with the M0 mockups. A unit test
  checks WCAG AA contrast (4.5:1) for every text colour on every surface, in both themes and both
  palettes.
- **Type scale:** Tailwind's text sizes are replaced by the spec's five: `text-xs` 12 px, `text-sm`
  14 px, `text-base` 16 px, `text-lg` 20 px, `text-xl` 28 px.
- **Chart colours.** Lightweight Charts needs plain colours, so the chart converts the oklch tokens
  by painting one pixel on a canvas. It re-reads them when the theme or palette changes.
- **Storybook 11** with the docs and accessibility add-ons, and theme and palette switches in its
  toolbar.
- **Deferred:** Playwright screenshot tests and the PWA manifest come with the first real screens
  (M2 and M3). Until then there is nothing worth taking screenshots of.
- **Bundle size.** The main bundle is about 200 kB gzipped (Supabase client, React, Radix). Split it
  further before checking the spec's Lighthouse target.
