# Swellchart

A web app for a small invite-only group of traders. It keeps a ledger of open price gaps,
generates competing Elliott Wave counts across timeframes, and turns each count into a trade plan
whose stop sits at the price that invalidates the count. It suggests and alerts; it never places
orders. The analysis is shared; each user's settings, plans, journal and alerts are their own.

- Design: [docs/technical-specification.md](docs/technical-specification.md)
- Assumptions and decisions: [docs/decisions.md](docs/decisions.md)
- Release, backup and restore, and what to do when something is wrong: [docs/runbook.md](docs/runbook.md)
- What v1 still needs: [docs/definition-of-done.md](docs/definition-of-done.md)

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
call that confirms the new password. The same actions are in Settings → Members and on the API under `/admin/users`, for
traders only: admins are reset or removed with this command.

## Market data

The worker (`uv run swellchart-worker`, needs `DATABASE_URL`) polls the exchanges' public endpoints,
no keys: closed 1m bars of BTCUSDT and ETHUSDT (Binance spot, Bybit perpetual) every minute, and for
the Bitcoin perpetual Bybit's mark price and current funding every minute, funding settlements hourly
and risk-limit tiers daily.
Bars are validated, stored and resampled; each closed (or revised) 15m to 1w bar of a watched
instrument then runs `pipeline.run_bar_close`. Run exactly one worker replica.

History comes from `swellchart-data`, from a terminal with the environment's `DATABASE_URL`:

```sh
cd backend
uv run swellchart-data check              # latest bar, mark price, funding and tiers; no database
uv run swellchart-data backfill           # every series (Bitcoin, then ether); resumes where it stopped
uv run swellchart-data backfill BTCUSDT@binance-spot --start 2026-12-01 [--restart] [--only bars|funding|tiers]
uv run swellchart-data repair BTCUSDT@binance-spot --start 2026-01-01   # missing minutes, older than 72 h; rebuilds the 15m-1w bars, dispatches nothing to the pipeline
uv run swellchart-data status
```

Run the first full backfill once per environment (one to two hours; until the 1m archive has run, about
1 to 1.5 GB of 1m bars stay in Postgres). Run the worker in a European region: Binance refuses US
addresses (HTTP 451; set `BINANCE_API_URL=https://data-api.binance.vision` if only Binance fails) and
Bybit reportedly does too. Check with `swellchart-data check` after deploying.

### Ether spot and perpetual

`ETHUSDT@binance-spot` and `ETHUSDT@bybit-perp` are candles only: no wave counts, fair value gaps,
trade plans or alerts are made for them, and both are hidden in the app (`watched = false`). After
the migration and a restart of the worker, the live feeds run by themselves. Load the history in
half-year stages, always with both keys (Bybit's series starts on 2021-03-15, and until then the
command reports it as up to date), so that the 1m bars go to the archive before the next stage.

Every end is a Monday, because the archive deletes whole weeks: after a stop inside a week it would
delete that week's first minutes, and the 1w bar would stay built from a part of the week. `backfill`
refuses any other `--end` (`--any-end` overrides this). The archive needs `SUPABASE_URL` and
`SUPABASE_SERVICE_ROLE_KEY` besides `DATABASE_URL`, and `DATABASE_URL` must be the session pooler
(port 5432, not 6543).

```sh
cd backend
uv run swellchart-data check ETHUSDT@binance-spot ETHUSDT@bybit-perp
# Wait until the worker has stored its first live bars: both must show a latest bar of today.
uv run swellchart-data status ETHUSDT@binance-spot ETHUSDT@bybit-perp
uv run swellchart-archive status          # note "database: N MB"
(set -e   # a failed step stops everything, the last stage included
for end in 2018-01-01 2018-07-02 2018-12-31 2019-07-01 2019-12-30 2020-06-29 \
  2020-12-28 2021-06-28 2021-12-27 2022-06-27 2022-12-26 2023-06-26 \
  2023-12-25 2024-07-01 2024-12-30 2025-06-30 2025-12-29 2026-06-29; do
  uv run swellchart-data backfill ETHUSDT@binance-spot ETHUSDT@bybit-perp --end "$end"
  uv run swellchart-archive run --after-backfill
  uv run swellchart-archive status
done
# the rest, up to now
uv run swellchart-data backfill ETHUSDT@binance-spot ETHUSDT@bybit-perp
uv run swellchart-archive run --after-backfill)
uv run swellchart-data status
uv run swellchart-archive verify
```

Stop if the database grows by more than 300 MB in one stage. In all, expect one to two hours, about
5 million spot and 3 million perpetual minutes, 150 to 180 MB more in Postgres and 150 to 250 MB in
the archive. If `data.hole_check_instruments` has been changed in Settings, the stored list replaces
the default: add the two ether keys there first. `data.spike_peers` merges key by key, so the two
ether entries apply without a change.

## Wave counts

For each timeframe of the instruments in `waves.instruments` (default: `BTCUSDT@binance-spot`), the
`waves` pipeline step searches Elliott wave counts over the swing pivots after every closed bar and
stores the best 20 as append-only snapshots (`scenario`, `scenario_head`, `scenario_event`). Read
them with `GET /scenarios?instrument=...&tf=...` and `GET /scenarios/{id}`. A full search is capped
at 15 s per instrument and timeframe. The Postgres tests (`tests/test_*_pg.py`, among them
`test_scenario_store_pg.py`) skip unless `SWELLCHART_TEST_DATABASE_URL` is set.

Each timeframe's counts are nested in the next higher timeframe's (`parent_id`; `children` are the
current counts that name a scenario as parent). Target zones cluster the count's own, its parent's
and its child's Fibonacci projections within max(0.5%, 0.5 × ATR), with open CME gaps, FVGs and
higher-timeframe targets as named confluence. `GET /analysis/summary?instrument=...` serves every
timeframe at once (top counts, trees, conflicts, gaps in target zones, invalidation ladder); it is
the copilot's main input.

Besides impulses, zigzags and flats the search finds leading and ending diagonals, contracting
triangles and combinations (double and triple threes). `waves.triangles` is on by default;
`waves.diagonals` and `waves.combinations` are off until calibrated (Settings › Waves › Search).
`waves.pattern_beam_width` is the number of partial counts each family keeps while the search is
within budget. A triangle's thrust data (the
widest part, the B-D line and the extreme of its last wave) is built by `waves.thrust` for the
trade planner; the target zones after a triangle project the widest part from the B-D line.

`waves.move_on_retrace` (Settings › Waves › Search, off by default) lets counts move on once their
wave has ended (#104): a wave taken back by that share gives way to its finished reading, a finished
impulse or diagonal reads "complete, correction in progress", and it gets targets for the
correction. `python -m swellchart.backtest.turns replay|report` measures, on 2018 to 2024 only, how
many weeks the leading 1d and 1w counts took to name each new wave after a major turn, with and
without a setting; it reads the database and writes nothing to it (`--help` lists the options).

## Trade plans

After the waves step, the `plans` step turns the BTC wave series' counts into trade plans for the
Bybit BTCUSDT perpetual, once per user who follows either instrument, with that user's risk settings
(Settings › Risk, Plan filters, Fees). A plan needs account equity. Levels come from spot and are
converted to the perpetual with the current basis; both are kept. Read them with `GET /plans` (with
the portfolio guard), `GET /plans/{id}`, `POST /plans/{id}/dismiss` and `POST /plans/{id}/journal`.
`test_plan_store_pg.py` needs `SWELLCHART_TEST_DATABASE_URL`.

The relative likelihood is a count's share among the up to 20 stored counts of its timeframe, so an
average one has 5%: that is the default minimum for a plan. A plan is left out when more than half
of the next higher timeframe's likelihood points the other way (the shares of those counts added
up), unless counter-trend plans are on. Counts that propose nearly the same entry and stop give one
plan, and a taken plan blocks that trade until it is closed. The step's log line counts, by reason,
the setups that became no plan, once per member (once per bar for `no_basis` and `no_follower`).

A triangle thrust plan's entry is a stop order on the triangle's B–D line, so it moves with every
bar of the plan's timeframe: `GET /plans` gives the level of the current bar and
`entry.line.levels` one per bar. An order placed on the exchange has to be moved at each bar close.
Once the plan is armed, taken, expired or dismissed, its figures stay at the level of that bar.

## Road maps

A road map is your own scenario written as stages (a direction, a price zone, optional dates and
cancel levels), kept at `/road-maps` and drawn on the chart of its market. The worker's `road_maps`
job follows every active map each minute from closed 1m bars and writes a `road_map` event when a
stage is reached or done, or the map is cancelled, and the member gets a Telegram alert for it
(Settings → Alerts → Road maps). Until the migration `20261225000100_road_maps.sql` is applied,
the job logs an error each minute and the endpoints fail; nothing else is affected. Until
`20261225000101_road_map_alerts.sql` is applied, a road map alert cannot be stored: the worker
retries it for an hour and then drops it, so apply it before deploying. Endpoints: `GET` and `POST /road-maps`, `GET`, `PUT` and
`DELETE /road-maps/{id}`, `PUT /road-maps/{id}/stage`. The active stage also shows what the engine's
counts say (`GET /road-maps/{id}/agreement`), and "What is in this zone?" lists the stored levels in a
price zone (`GET /zone-measure`); both only read. `test_road_map_store_pg.py` needs
`SWELLCHART_TEST_DATABASE_URL`. The rules are in the technical specification.

## Trend filter

A size limit for the long side of Bitcoin, worked out once a day from Bitstamp BTC/USD daily closes
(a trend score over four look-backs, lowered when price swings a lot). It is risk control: it changes
no plan or size. It is shown by the chart header and on the Plans screen, as a strip under the daily
and weekly chart (switch "Trend filter" in the chart overlays; a thin line is flat, a low bar half, a
high bar full), and on long plans: one line on a plan that has not ended when the filter is flat for the day the plan was made, and
today's size limit by the suggested size. The past values are as computed now, so a changed setting or
a corrected candle changes them. A changed limit sends a
Telegram alert (Settings → Alerts → Trend filter). The worker's `trend_filter` job reads the missing
daily candles from 00:01:30 UTC, retries every 5 minutes and recomputes when needed. The history must
be there first: `uv run swellchart-data backfill BTCUSD@bitstamp-spot`, once.

When deploying, apply the migration `20261225000300_trend_filter.sql` first: without it the job logs
an error every 5 minutes, the endpoints fail and the badge shows nothing. Redeploy the backtest
service before the next run, as after every new setting. Endpoints: `GET /trend-filter` and
`GET /trend-filter/history`. `test_trend_store_pg.py` needs `SWELLCHART_TEST_DATABASE_URL`. The rules
are in the technical specification.

## News

Headlines from free public feeds (CoinDesk, The Defiant, Federal Reserve, BEA, SEC, CFTC, Coinbase's status page), stored
with the time the app received them: headline, link, times and the feed's own short summary, never article text. They are
context, not a signal. The worker's `news` job reads the feeds that are due; `GET /news` serves the headlines, newest first,
one entry per item of a source (the same news from two sources is two entries, on purpose), with each source's state;
`GET /news/marks?tf=` serves the marks of a chart. The
app shows them in the drawer's News tab (desktop) and on `/news` (the market sheet leads there on a phone), with filters by
topic and source, and names a source that is silent or cannot be read. The live chart (15m to 1d, not the grid or
replay; switch "News" in the chart overlays) marks the headlines seen as they came out on hacks and outages, ETFs,
regulation and US macro, at the time the version that first said so was received: every source on 15m (the last 14 days) and 1h, official sources
only on 4h and 1d. A click or tap on a mark shows its headlines; with the keyboard, the "News headlines in view" button
after the chart does. Left of the first stored read the chart says that news marks start there.

A member can switch on Telegram messages per topic in Settings › Alerts › News (all off; at most 4 an hour, 1 to 20; none
in quiet hours; with `TELEGRAM_BOT_TOKEN` the worker's `news_alerts` job sends them). The daily brief has its own "In the
news" block. Neither reaches the model. In production, apply `20261225000501_news_alerts.sql` with
`supabase db push --include-all` before or right after the worker.

Until the migration `20261225000500_news.sql` is applied, the job logs an error each minute and
the endpoint fails; nothing else is affected. `test_news_store_pg.py` and `test_news_tree_pg.py` need `SWELLCHART_TEST_DATABASE_URL` and empty the
news tables.

`20261227000100_news_tree.sql` makes room for one more source, `tree` (Tree News, #140). The worker connects to it only
with `TREE_NEWS_ENABLED` ([runbook](docs/runbook.md#tree-news)); lists without a source filter, chart marks, alerts, the
brief and `news export` keep to the feeds.

```sh
cd backend
uv run swellchart-data news check --titles    # ask each source once and show the labels (no database)
uv run swellchart-data news status            # last read, newest headline, trouble and next try per source
uv run swellchart-data news export --out news.parquet --start 2026-12-01    # or .csv; read-only
uv run swellchart-data news relabel --dry-run    # after changed rules, once the worker is deployed; then without --dry-run
```

**Adding a source:** first check that its terms allow this use. Then add it to `NewsSource` (`domain.py`), in a new
migration to the two source checks, and to `FEEDS`, `NAMES` and `SOURCES` (`news/sources.py`; `crypto_site=True` for a crypto news
site; an official publisher also to `OFFICIAL` there). **Removing one:** delete its line in `SOURCES` (not in `FEEDS`); what it sent stays stored and shown.

## Market context

Context beside the analysis, never a signal: no count, plan or back-test reads it. It has crowd
positioning, implied volatility and the US release calendar.

Every hour (minute 4), and at start, the worker reads two public endpoints without a key: the account
long/short ratio of the BTCUSDT perpetual, from Binance or Bybit (Settings › Analysis › Market
context), and Deribit's BTC volatility index. Each is compared with its last 30 days ("crowded
long", "tense"), shown in the Context card (and, on Bitcoin charts, as a warning above the chart) and served
at `GET /market-context`; every hour stored is kept. If the chosen exchange refuses the server, the
card and the worker's log say so, and an admin chooses the other one; the app never switches or mixes
them by itself.

The release calendar holds Federal Reserve statements, CPI and the jobs report, read from the official
schedule pages and shown in a Context card beside the chart, as marks on the chart, on open plans and
in alerts while a release is close (`context.warn_before_minutes`, `warn_after_minutes` in Settings ›
Analysis), and served at `GET /releases`.

The worker reads each page once a week, so nothing has to be done by hand. When a site refuses it
(`releases status` says `refused`), save the schedule page in a browser, then

```sh
cd backend
uv run swellchart-data releases status                    # what is stored and how it was read
uv run swellchart-data releases read [EVENT]              # ask the sites now
uv run swellchart-data releases load cpi saved-page.html  # or jobs_report; "-" reads stdin
```

`load` prints what it added, changed and removed: check it. Pasted text must begin with the page's
heading, which says whose dates they are. A page that would remove at least two more coming dates than
it adds, in total or in any one year, is not stored; if the removals are right, add `--allow-removals`. The pages are
<https://www.bls.gov/schedule/news_release/cpi.htm> and
<https://www.bls.gov/schedule/news_release/empsit.htm>. With `CALENDAR_CONTACT_EMAIL` set, the worker
sends that address to BLS, which asks automated clients for a contact. After loading by hand, load
again when the app says the calendar may be out of date (under 45 days of dates are left, or the load
is over 200 days old).

In production, apply `20261225000400_release_calendar.sql` and `20261225000401_market_context.sql`
before deploying. Until then the context endpoints and the worker's context jobs fail.
`test_release_store_pg.py` and `test_context_store_pg.py` need `SWELLCHART_TEST_DATABASE_URL`. No test
calls the sites.


## Total crypto market cap

The total value of all crypto, with Bitcoin's and ether's shares of it, sampled every five minutes.
These are samples of a source's figure, not trades: there are no candles. No alert, count, plan,
back-test, brief or copilot tool reads them.

| Source | What it is | Kept as |
| --- | --- | --- |
| [CoinMarketCap](https://coinmarketcap.com) | The address its web site draws its chart from: no key, **not a documented API**, so it can change or stop any day. That is why the values are stored. | The series shown. History from 2017-08-17; each sample has the source's own time. |
| [CoinLore](https://www.coinlore.com) | A public address for the total of now, without a key | A spare series, from the day it was switched on; each sample has the time of reading. |

The two differ by several percent and are never joined into one line. Wherever a series is shown, its
source's name and link go with it. **The sources' terms are to be checked before the app is opened to
others.** A share the source does not give (ether's in the early years) is stored as null, never 0.

The worker asks CoinMarketCap for the last hour and stores what is missing, so a short break heals by
itself; after a longer one it asks for up to seven days at once. It asks CoinLore for the total of now.

Load the history once, by hand, also while the worker runs:

```sh
cd backend
uv run swellchart-data market-cap backfill           # [--start 2017-08-17] [--end], about 500 requests
uv run swellchart-data market-cap status             # first, last, count, missing samples per year
```

It takes one request every three seconds (about half an hour in all), goes week by week and skips a
full week that lacks at most three samples, so running it again goes on where it stopped. A week the
source itself has holes in is asked once in each run, and the output says how many stay missing. For
a single hole, give a range shorter than a week around it (`--start 2027-01-13T11:00 --end
2027-01-13T11:30`): that is asked for whatever it lacks. A row that cannot be read is skipped and
counted. **Every jump of more than 10 % that is kept is printed with its time and values: look at
them.** A refusal (403, 429 or a challenge page) stops it; do not work around it. About a million
rows: some 65 MB of table and 40 MB of index.

Before storing, a total outside 0.02 to 50 trillion USD or impossible shares are left out. For
CoinMarketCap the live job and the loader follow one rule, judging a sample by both sides:

- a single sample more than 10 % away from the last kept one and from the next, while those two
  agree within 10 %, is left out;
- so is a run of up to six samples that are all more than 50 % away from both sides, while the sides
  agree;
- live, the newest sample waits if it moved more than 10 %, and up to six wait if they moved more
  than 50 %; a source's very first samples count from the first one the next two agree with.

So a fall of 15 % that is back ten minutes later is kept. **A real move lasting a single sample is
lost, and a wrong value lasting longer than these rules say is kept.** The live job also takes over
values the source changes within the last hour, nothing older; the loader never replaces a sample.
CoinLore gives one reading at a time, so a move of more than 10 % (and the very first reading) waits
until three readings in a row each agree with the one before. A source that stops changing is stored
as it says, and after an hour the route says it is not updating (`market_cap/checks.py`).

Look at it with `GET /market-cap?tf=1h` (15m, 1h, 4h, 1d, 1w; weeks start Monday 00:00 UTC;
`source=coinlore` for the spare), which answers each period's last value, lowest and highest sample
and number of samples, the oldest sample's time, and whether it is up to date; or in the database:

```sql
select source, ts, total_usd, btc_percent, eth_percent from market_cap_sample
  where source = 'coinmarketcap' order by ts desc limit 12;
select * from market_cap_source;  -- the last try, the last good read and why a try failed
```

Settings › Analysis › Market context has the switch for both (`context.market_cap_enabled`, on). In
production, apply `20261227000200_market_cap.sql`; before that the worker logs that the tables are
missing and the route answers `unavailable`. `test_market_cap_store_pg.py` needs
`SWELLCHART_TEST_DATABASE_URL`. No test calls a source.


## Telegram alerts

The worker turns new events into each user's alerts and sends them to the chat that user linked.
One bot serves everyone. Without `TELEGRAM_BOT_TOKEN` there are no alerts, and the worker and the
API run as usual.

Set up:

1. Create a bot with [@BotFather](https://t.me/BotFather) (`/newbot`) and copy its token. It is a
   secret: it goes in the environment only.
2. Set `TELEGRAM_BOT_TOKEN` and `WEB_APP_URL` (the web app's public address, for the links in
   messages) on the **worker**: `.env` locally, the worker's Railway variables in production. The API
   needs neither. Use a different bot for local development: two workers polling one bot fight over
   its updates.
3. Each member opens Settings › Telegram, presses "Link Telegram" and starts the bot from the link,
   or sends it `/start <code>`. Codes work once, for 15 minutes. `/status` shows the link, `/stop`
   removes it. The bot answers a chat that is not linked only on `/start` and `/status`.

Each member chooses in Settings › Alerts what they are told (new gaps, gap fills, price near a gap,
scenario invalidations and targets, new plans and entries, feed problems for admins; gap alerts say when
price filled the gap, as CME data can arrive hours later), the quiet
hours (alerts are held and sent when they end, also those delayed into them by a stale feed or a
retry; only feed alerts and the test alert are not held) and the window in which a repeat is not
sent again. A feed that keeps flapping sends at most one "stale" and one "live again" per window,
and the last state always arrives. A "feed stale" alert is sent only when the feed is still stale 2
minutes after it was marked so, and "live again" only to someone who was told it was stale.
The worker checks for events every 5 seconds and for price near an open BTC gap every minute.
Alerts about the market or an open position say when a US release is close, and a member can switch on
a heads-up a chosen time before each release (off by default). Alerts that depend on a stale feed wait until it is live again, or are dropped after 6 hours. Any
alert not sent within 24 hours is dropped (quiet hours never cause this), as is a "stale" or "live
again" the feed has since moved on from. Settings › Telegram lists the recent alerts and what
happened to each.

To be told when the worker itself is down, use [Healthchecks.io](https://healthchecks.io): create a
check with a period of 1 minute and a grace time of 9 minutes, set `HEALTHCHECK_PING_URL` on the
worker to its ping URL (also a secret), and add Healthchecks' own Telegram integration. It must not
use this bot's token: the worker reads the bot's updates.

`test_alert_store_pg.py` and `test_telegram_store_pg.py` need `SWELLCHART_TEST_DATABASE_URL`. No test
calls Telegram.

In production, apply `20261222002100_telegram_alerts.sql` with `supabase db push --include-all`
(it is older than a migration already on main) as soon as this code is deployed: alerts and the
Telegram endpoints fail until it is in.

### Daily brief

A member who switches on "Daily brief" in Settings › Alerts and picks a time gets one Telegram
message a day at that time in their own zone: the top count per timeframe with its invalidation
level, what changed in the last 24 hours, CME gaps filled, their armed plans, the US releases due
in the next 24 hours, and at most 5 headlines since the last brief (see News). A time inside
quiet hours moves to when they end. A brief the worker could not send at its time still goes out up
to 3 hours late, then is skipped until the next day (so switching it on shortly after the chosen time
sends one at once). It needs no endpoint and no setting beyond the two above, and it uses the alert
outbox, so the same delivery rules apply.

With `ANTHROPIC_API_KEY` set on the **worker** (optional, the same key as the API's), each brief
opens with one or two sentences the model writes per analysed market, without any figure. All
members share them: one call per market and 15-minute bar at which someone's brief is due, about
1–1.5 cents each. Without the key, or when the model fails, the brief goes out without them.

`test_brief_store_pg.py` needs `SWELLCHART_TEST_DATABASE_URL`. No test calls Telegram or the model.

In production, apply `20261222002800_daily_brief.sql` with `supabase db push --include-all` as soon
as this code is deployed: until then the brief job logs an error every minute and sends nothing.

## Bybit account

Each member can connect their own Bybit account with a **read-only** API key (spec: Bybit account
sync). The API seals the key with a public key and cannot read it back; only the worker holds the
private half. The worker then checks the key at start and every 5 minutes, reads equity, positions,
stops, fills and fees, listens to Bybit's private stream and alerts. Swellchart never places,
changes or cancels an order. Only the global site (`api.bybit.com`) is supported.

| Variable | Where | What |
|---|---|---|
| `BYBIT_KEY_SEAL_PUBLIC_KEY` | API only | seals members' keys; unset: none can be connected |
| `BYBIT_KEY_SEAL_PRIVATE_KEY` | worker only, **never the API** | opens them; unset: the sync is off |
| `WORKER_OUTBOUND_IPS` | API only | the worker's fixed addresses (Railway's static ones, or the relay's), a JSON list, shown to members |
| `BYBIT_RELAY_ADDRESS`, `_PORT` (22), `_USER` (`swellchart-relay`), `_HOST_KEY`, `_PRIVATE_KEY` | worker only | the [relay](#a-relay-with-a-fixed-address); all unset: Bybit is called directly; some unset: the sync is off |

Without the private key the worker logs `Bybit account sync off` and runs as before. A change of
the sealing keys makes every member connect again.

The fills of a plan's instrument are matched to the member's plans. `GET /matches` answers the
proposed and confirmed matches with their fills and changes nothing; `POST /matches` names fills and
says which plan they are the trade of (with the prices to keep in the journal), or that they belong
to none (the screens come with #37).

A member can size on the account instead of their own figure: `PUT /settings` with
`{"risk": {"equity_source": "bybit"}}` (the switch comes with #37). Without a usable figure from the
account there are then no new plans; an old one is used and named. The account's taker fee replaces
the default fee, and open positions count in the portfolio guard and in warnings on plan cards,
whatever the equity source.

**Push the migration `20261223000500_journal_match.sql`, then merge.** It only adds columns and
indexes, so the running version works with it, while the new API cannot serve `GET /plans` without
it. If a later-numbered migration is already in the database, `supabase db push` needs
`--include-all`.

### Turning it on

1. **A fixed address: Railway Pro or a relay.** On the Pro plan: Railway › worker › Settings › Networking, enable
   Static Outbound IPs, note **every** address and redeploy; the worker then calls every exchange from a new address, so
   watch the market feeds for an hour. Otherwise set up a [relay](#a-relay-with-a-fixed-address); its address is the
   one to bind.
2. On your own computer run `cd backend && uv run swellchart-admin bybit keygen`. Put the private
   value in the worker's variables and your password manager, the public value in the API's, with
   `WORKER_OUTBOUND_IPS`.
3. Deploy the worker first (its log says `Bybit account sync on, directly` or `on, through the relay`), then the API.
4. At Bybit (bybit.com only: accounts on its regional sites cannot be connected), create a
   **system-generated** API key with **API Transaction** as its use: **Read-Only**, bound to every
   address of step 1,
   with reading of orders and positions of the unified account and nothing else. No withdrawal, no
   transfers.
5. Connect it in the web app: Settings › Bybit connection. (Without the web app:
   `uv run swellchart-admin bybit connect <user id>` with the API's `DATABASE_URL` and public key.)
6. Within a minute the section says Connected, with every check passed
   (`uv run swellchart-admin bybit status <user id>` says the same). `missing_permission`: the
   worker's log names the refused path; add only the matching read permission. A `problem:` line
   about the fee rate in `bybit status`: the same, the log names the path. `relay_down`: the
   worker's log says why (`Bybit relay down: …`).

### A key that can do too much, and switching off

`stopped / not_read_only` or `stopped / can_withdraw` means the key that was pasted can trade or
withdraw. Swellchart removed its copy, but the key still works at Bybit: **delete it at Bybit at
once**, check the account's open orders, positions, withdrawal history and list of API keys, and
only then make a new read-only one. If you see an order, withdrawal or key you do not know, delete
that key, change your Bybit password and contact Bybit's support.

To switch the sync off in an emergency, delete the key at Bybit (nothing can read the account with
it from then on) and unset `BYBIT_KEY_SEAL_PRIVATE_KEY` on the worker, then redeploy it. That stops
every member's sync; the sealed keys stay stored until their members disconnect.

### First connection: what to check

Open the Bybit account screen (`/account`; on a phone, Settings › Bybit account).

- Add to an open position and see whether its "Opened" time changes. Bybit does not say; a new
  one counts as a new position, so its two minutes without a stop start again.
- Equity, each position's size, entry, stop and liquidation price, and the last fills match Bybit's
  app. The margin mode reads Isolated margin.
- A small filled order that fits a plan shows under "Trades to confirm" on the Plans screen.
- The position lines on the chart of the perpetual match Bybit's app: entry, stop, take-profit and liquidation price.
- Settings › Risk and sizing shows both equity figures, your own and the one of the account.
- Moving a stop at Bybit changes the one on the screen within about 10 seconds. Do not remove a stop to
  test the alert.
- A search of the API's and the worker's logs for the first 6 characters of the key finds nothing.
- A second read-only key **without** a bound address ends as `stopped / ip_not_bound`. Delete it at
  Bybit and connect the right one again. **Never test with a key that can trade.**
- The worker's log shows no `unreadable nextPageCursor`: Bybit's documentation does not say how the
  last page of a list looks.
- With a relay: the worker's log says `Bybit account sync on, through the relay` and `Bybit relay up`. `stopped` or
  `blocked / ip_mismatch` means the key is bound to another address than the relay's.

### A relay with a fixed address

A server of your own with a fixed IPv4 address (Debian 12, Ubuntu 22.04 or newer; with admin rights) can stand in for
Railway's static addresses. The worker opens an SSH tunnel to it that leads only to Bybit. The server sees encrypted
traffic and holds no key of yours. You add a second, separate SSH service to it; its normal SSH is not changed, so you
cannot lock yourself out. It takes about 20 minutes. Replace `<relay address>` with the server's IPv4 address.

**Who does what.** Alone, you do every step. Or an operator, whoever sets the worker's variables, does steps 1, 7 and 8
on their own computer and you do only steps 2 to 6, **on the server**. They need one thing from the operator, the public
key line of step 1. You send back the host key line of step 3 and the address of step 5. All three are public.

**1. On your own computer (the operator's, if there is one): make the key pair.** Keep this terminal open until step 8.

```sh
cd backend
umask 077; dir=$(mktemp -d)
ssh-keygen -q -t ed25519 -N '' -C swellchart-relay -f "$dir/key"
cat "$dir/key.pub"
```

Expected: one line, `ssh-ed25519 AAAA… swellchart-relay`. That is the public half, for step 4.

**2. On the server: a user that can do nothing.**

```sh
sudo useradd --system --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin --password '*' swellchart-relay
getent passwd swellchart-relay
```

Expected: one line that ends in `/usr/sbin/nologin`. `*` means that no password works.

**3. On the server: the service's own identity.**

```sh
sudo install -d -m 755 /etc/swellchart-relay
sudo ssh-keygen -q -t ed25519 -N '' -C swellchart-relay-host -f /etc/swellchart-relay/host_key
cat /etc/swellchart-relay/host_key.pub
```

Expected: one line, `ssh-ed25519 AAAA… swellchart-relay-host`. Note it: it is `BYBIT_RELAY_HOST_KEY`. The worker
refuses any other server.

**4. On the server: who may come in, and what for.** First see that port 2222 is free:

```sh
sudo ss -ltnH 'sport = :2222'
```

Expected: nothing. If it prints a line, choose another port here and below, but not 25, 465, 587 or 2525: Railway
blocks those.

The next block has `<public key>` in it: replace it in a text editor before pasting, all on one line, with the line of
step 1.

```sh
sudo tee /etc/swellchart-relay/authorized_keys >/dev/null <<'EOF'
restrict,port-forwarding,permitopen="api.bybit.com:443",permitopen="stream.bybit.com:443" <public key>
EOF
sudo tee /etc/swellchart-relay/sshd_config >/dev/null <<'EOF'
# Swellchart's relay: a second SSH service that leads only to Bybit. The server's own SSH is separate.
Port 2222
# Also the family of the connections to Bybit: its keys are bound to an IPv4 address.
AddressFamily inet
HostKey /etc/swellchart-relay/host_key
PidFile none
UsePAM no

AllowUsers swellchart-relay
AuthorizedKeysFile /etc/swellchart-relay/authorized_keys
AuthenticationMethods publickey
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin no
LoginGraceTime 20
# One address cannot fill the queue of those who have not signed in yet and keep the worker out.
PerSourceMaxStartups 5

AllowTcpForwarding local
PermitOpen api.bybit.com:443 stream.bybit.com:443
PermitListen none
AllowStreamLocalForwarding no
AllowAgentForwarding no
X11Forwarding no
PermitTunnel no
PermitTTY no
PermitUserRC no
MaxSessions 0

ClientAliveInterval 30
ClientAliveCountMax 3
EOF
sudo chmod 644 /etc/swellchart-relay/authorized_keys /etc/swellchart-relay/sshd_config
ssh-keygen -lf /etc/swellchart-relay/authorized_keys
```

Expected: one line, `256 SHA256:… swellchart-relay (ED25519)`. A wrong key, `<public key>` left as it is or a line cut
in two, says `/etc/swellchart-relay/authorized_keys is not a public key file`: run the block again with the whole line
of step 1.

**5. On the server: start it.** It checks its settings first and does not start with a mistake in them.

```sh
sudo tee /etc/systemd/system/swellchart-relay.service >/dev/null <<'EOF'
[Unit]
Description=Swellchart relay (SSH tunnel to Bybit only)
Wants=network-online.target
After=network-online.target

[Service]
# "started" only once it listens.
Type=notify
# Its log lines carry this name, not that of the shell that starts it.
SyslogIdentifier=swellchart-relay
# A /run of its own. The normal SSH service removes /run/sshd whenever it stops, as an update of openssh-server
# can make it do, and this service could then take no connection. The other paths are for looking up names.
RuntimeDirectory=swellchart-relay
TemporaryFileSystem=/run:mode=0755
BindReadOnlyPaths=/run/swellchart-relay:/run/sshd -/run/systemd/resolve -/run/resolvconf -/run/NetworkManager
BindPaths=/run/systemd/notify
# More than the relay ever needs, so that whoever holds the key or finds the port cannot use up the server.
TasksMax=64
MemoryMax=128M
ExecStartPre=/usr/sbin/sshd -t -f /etc/swellchart-relay/sshd_config
# The log goes through a pipe that sshd opens itself (-E). With -e, the OpenSSH 9.6 of Ubuntu 24.04 loses count of
# who has not signed in yet, and PerSourceMaxStartups does nothing.
ExecStart=/bin/bash -c 'exec /usr/sbin/sshd -D -E /proc/self/fd/2 -f /etc/swellchart-relay/sshd_config 2> >(trap "" TERM; exec cat >&2)'
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable --now swellchart-relay
systemctl is-active swellchart-relay
curl -4 -s https://api.ipify.org; echo
```

Expected: a line that starts with `Created symlink`, then `active`, then the server's IPv4 address. **That address** is
the one to bind at Bybit; usually it is `<relay address>`, the one you reach the server at. After
`curl: command not found`, run `sudo apt-get install -y curl` and the last line again. A service that cannot start says
so at `enable --now`: `sudo journalctl -u swellchart-relay -n 20` names the wrong line or the port that is taken.

**6. On the server and at your provider: the firewall.** `sudo ufw status`: if it says `active`, run
`sudo ufw allow 2222/tcp comment 'swellchart relay'`. `ufw: command not found` means that there is nothing to open on
the server. Never run `ufw enable` on a server where it is inactive: it can lock you out. If your hosting provider has a
firewall in its control panel, allow incoming TCP 2222 there too. Railway's addresses change, so the port is open to
everyone; only the key of step 1 gets in. With an operator, you are done: send them the line of step 3, the address of
step 5 and the port if it is not 2222. If you reach the server at another address than step 5 printed, send that one
too: it is their `<relay address>`, for steps 7 and 8.

**7. Back on your own computer (the operator's): test it.** Put the line of step 3 between the quotes.

```sh
export BYBIT_RELAY_ADDRESS=<relay address> BYBIT_RELAY_PORT=2222
export BYBIT_RELAY_HOST_KEY='<the line of step 3>'
export BYBIT_RELAY_PRIVATE_KEY="$(base64 < "$dir/key" | tr -d '\n')"
uv run swellchart-admin bybit relay-check
```

Expected: it ends in `The relay works.` Stop it with Ctrl-C if you must: one that is killed can leave its `ssh` and a
copy of the key behind (`pkill -f swellchart-relay-; rm -rf /dev/shm/swellchart-relay-*`). Otherwise:

| It says | Look at |
|---|---|
| `it cannot be reached` | step 6, the address and the port |
| `its host key is not the pinned one` | the line of step 3 |
| `it refuses the key or the user` | the public key in step 4 |
| `it does not allow the connection to Bybit` | the `permitopen` and `PermitOpen` lines of step 4 |
| `does not answer through it` | on the server: `getent ahostsv4 api.bybit.com` must print addresses |
| `answered with HTTP 403` | Bybit refuses this server's address, so this server cannot be the relay |

After several refused tries, wait a minute before the next one: a server with a new OpenSSH stops answering your address
for a while, and you see `it cannot be reached` although the fault is put right.

Then see that the key can do nothing else. Each of these **must fail**:

```sh
printf 'swellchart-relay %s\n' "$BYBIT_RELAY_HOST_KEY" > "$dir/known_hosts"
attempt() {
  port=$1; shift
  ssh -F none -i "$dir/key" -o IdentitiesOnly=yes -o BatchMode=yes -o ConnectTimeout=10 \
    -o ExitOnForwardFailure=yes -o HostKeyAlias=swellchart-relay -o UserKnownHostsFile="$dir/known_hosts" \
    -l swellchart-relay -p "$port" "$@"; echo "exit code $?"
}
attempt 2222 <relay address>                          # a terminal
attempt 2222 <relay address> id                       # a command
attempt 2222 -W example.com:443 <relay address>       # another website
attempt 2222 -W 127.0.0.1:22 <relay address>          # another service on the server
attempt 2222 -N -R 8022:127.0.0.1:22 <relay address>  # opening a port on the server
attempt 22 <relay address>                            # the normal SSH of the server
```

Expected: `exit code 255` each time. The first two say `open failed`, the next two `administratively prohibited`, the
fifth `remote port forwarding failed`. The last says `Host key verification failed` (after a warning that the host
identification has changed, which is right here), or `Connection refused` or `timed out` if the normal SSH is closed to
the internet or on another port. If one of them gives a prompt, prints something else
or keeps waiting, stop: run `sudo systemctl disable --now swellchart-relay` on the server and compare step 4.

**8. On your own computer (the operator's): hand the key to the worker, and forget it.**

```sh
printf '%s\n' "$BYBIT_RELAY_PRIVATE_KEY"
```

In Railway › worker › Variables set `BYBIT_RELAY_ADDRESS`, `BYBIT_RELAY_PORT` (`2222`), `BYBIT_RELAY_HOST_KEY` and
`BYBIT_RELAY_PRIVATE_KEY` (the one long line just printed; then its menu › Seal, so that nobody can read it back). On the
**API** set `WORKER_OUTBOUND_IPS` to `["<the address of step 5>"]`. Never set the private key on the API. Then:

```sh
rm -r "$dir"; unset BYBIT_RELAY_PRIVATE_KEY
```

and close the terminal. The key needs no backup: a new one takes two minutes.

The worker opens the tunnel only once it also has the sealing key (`BYBIT_KEY_SEAL_PRIVATE_KEY`, step 2 of
[Turning it on](#turning-it-on)). Until then its log says only `Bybit account sync off: BYBIT_KEY_SEAL_PRIVATE_KEY is
not set`, and the relay's variables are not read. With the sealing key, after the redeploy: `Bybit relay up` and
`Bybit account sync on, through the relay`.

**A new key** (once a year, or when the old one may have leaked): steps 1, 4 (the `authorized_keys` command and the check at the end), 7
and 8.
If it leaked, also `sudo systemctl restart swellchart-relay`, which ends the connections of the old one.

**When it stops working.** `bybit status` says `relay_down` and the worker's log says why; it keeps trying, at least
every 5 minutes, and the sync catches up by itself. On the server: `systemctl status swellchart-relay` and
`sudo journalctl -u swellchart-relay -n 50`. `fork: Resource temporarily unavailable` there means that more connections
are open than the service allows, and new ones are turned away: run `sudo systemctl restart swellchart-relay`. The
worker holds one connection. If the log shows many that signed in (`Accepted publickey`), the key has leaked: make a new
one (above), then restart. `Missing privilege separation directory: /run/sshd` there means that the installed unit is
not the one of step 5: run that step's commands again, then `sudo systemctl restart swellchart-relay`. After an update
of `openssh-server`, run `sudo systemctl restart swellchart-relay` too. fail2ban bans addresses that fail to sign in; if
the log on the server is silent, look for a ban with `sudo fail2ban-client status sshd`.

**To remove everything.** Without its variables the worker calls Bybit directly, so first delete the members' keys at
Bybit or unset `BYBIT_KEY_SEAL_PRIVATE_KEY`. Then delete the worker's `BYBIT_RELAY_*` variables, and on the server:

```sh
sudo systemctl disable --now swellchart-relay
sudo rm -r /etc/swellchart-relay /etc/systemd/system/swellchart-relay.service
sudo systemctl daemon-reload
sudo userdel swellchart-relay
sudo ufw delete allow 2222/tcp      # only if you added it
```

The normal SSH was never changed. Remove the port from the provider's firewall too.

## Railway services

The three services build the same image from `backend/`. The API and the worker are connected to
this repository; the backtest service has no source and is uploaded by hand
([below](#backtests)). Their settings are set by hand in each service's **Settings** in Railway;
there are no config files in the repository.

| Setting | API | Worker | Backtest |
|---|---|---|---|
| Root directory | `/backend` | `/backend` | none: the upload is `backend/` |
| Builder | Dockerfile (`Dockerfile`) | Dockerfile (`Dockerfile`) | Dockerfile (`Dockerfile`) |
| Start command | `swellchart-api` | `swellchart-worker` | `swellchart-backtest drain` |
| Health check path | `/health` | none | none |
| Cron schedule | none | none | `*/5 * * * *` |
| Restart policy | On failure | Always | Never |
| Replicas | 1 | **1**, never more | 1 |
| Source | GitHub, `main` | GitHub, `main` | **none**: `railway up` by hand |
| vCPU and memory | as now | as now | 4 vCPU, 8 GB |

The backtest service's variables: `DATABASE_URL` (direct or session pooler), `SUPABASE_URL`,
`SUPABASE_SERVICE_ROLE_KEY`, `BACKTEST_WORKERS` (4) and `BACKTEST_CHUNK_MAX_RSS_MB` (1536). The
API's and the worker's are described with their features.

## Backtests

`POST /backtests` queues a walk-forward backtest of the BTC wave series with the caller's own risk
settings and the shared analysis settings as they are at that moment. `GET /backtests/{id}` shows
its progress and, when done, the report (plans per setup, confidence and timeframe, what became of
the wave counts and what became of the setups); `GET /backtests` lists your runs. Runs are personal.

The body may set `start`, `end`, `equity_usd` and `timeframes` (a subset of the analysed ones).
The range is trimmed to the days with 1m data, and the response says what it covers and roughly
how long it will take. 15m is most of that time: by extrapolation from synthetic data, a year
with every timeframe takes about 13 hours and 2018 to today about a day and a half on 4 workers
(about 6 hours without 15m). See `docs/decisions.md`: nothing was timed on real data.
`POST /backtests/{id}/cancel` stops a queued or running run (its owner or an admin).

The Backtests screen does all of this: the form shows an estimate before anything is queued, the run
page shows each year's progress, and a finished run has its report. Two endpoints are there for it:
`POST /backtests/estimate` (the covered range and the time and CPU per timeframe; it stores nothing)
and `GET /backtests/{id}/curve` (the closed trades of your finished run, in exit order).

Compute the CME gap and FVG ledgers for the range first (`swellchart-data gaps history`, `gaps
fvg`, `gaps fills`): the replay reads them and does not build them.

The `backtest` Railway service picks up queued runs and calibration fits and exits when none are
left (its settings are under [Railway services](#railway-services)). A run can take more than a day,
and **a redeploy stops it** (it resumes at its unfinished years, losing those under way). So the
service is not connected to the repository: a merge never deploys it.

To create it:

1. Apply migration `20261222002300` to the database. It sorts before `20261222002600`, so if that
   one is already applied, `supabase db push` needs `--include-all`.
2. In Railway, add an empty service named `swellchart-backtest`, with no source, and the settings
   and variables in [Railway services](#railway-services).
3. Deploy it as below.

To deploy it, after a merge that changes `backend/` or adds a migration: apply the migration first,
wait until no run is `running` (`select id, started_at from backtest_run where status =
'running'`), and upload a clean copy of `backend/` from `main`:

```sh
git fetch origin
dir=$(mktemp -d)
git archive origin/main:backend | tar -x -C "$dir"
cd "$dir" && railway link                     # choose the project and environment
railway up --service swellchart-backtest
```

Do not leave it long: a run queued by a newer API can carry settings an older service rejects. A
longer draining time would not save a run, as a year takes hours. Railway's cron does not start a
second copy while one runs, and the service records how many years it replays at once, which the
API's duration estimate uses.

Locally, with the same `DATABASE_URL`, `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY`:
`cd backend && BACKTEST_WORKERS=1 uv run swellchart-backtest drain --once`, or, for a dry run that
writes nothing and prints each year's runtime, memory and the report,
`uv run swellchart-backtest replay --start 2024-01-01 --end 2024-02-01 --equity 10000`.
`test_backtest_store_pg.py` needs `SWELLCHART_TEST_DATABASE_URL`.

## Calibration

A relative likelihood becomes a calibrated probability, with its sample size, once an admin has
fitted a calibration on a backtest of their own and applied it. Counts and plans have their own
curves: of the past counts first shown (or plans made) with a similar likelihood, the share that
reached the first target before price broke the count (or the stop). A count the backtest stops
storing is followed on by price until one of the two happens. A plan below the reward-to-risk
minimum of the fitted run has no figure. The curves are fitted on 2018 to 2024
and tested on 2025 on, so a run needs 1m data from those years. Admins do this on the screen:
a finished run's report queues a fit, and Backtests → Calibration shows the fits, applies one and
undoes it. The API behind it:

1. `POST /calibration/fits` `{"backtest_id": 7}` queues a fit of your succeeded run of the current
   engine version. `"tune": true` (the default) also tunes the guideline weights, which needs the
   scoring data that runs started by an admin keep (the newest 3 succeeded, in the private bucket
   `backtest-features`); a run without it needs `"tune": false`, or the request
   answers 409. Data that turns out unreadable or does not reproduce leaves only the tuning out: the
   curves are fitted and the report says why. The backtest service works it off before its next run, so it waits while a
   backtest runs. A fit whose process dies or that the service is stopped during fails with the
   reason: queue it again.
2. `GET /calibration/fits/{id}` shows the report: each curve with its test on 2025 on, what tuning
   changed and whether it was better, worse or no clear difference, and `blocked`, why it cannot be
   applied now.
3. `POST /calibration/fits/{id}/apply` `{"weights": false, "expected_current": null}` puts it in
   force for everyone. `"weights": true` also writes the tuned weights into the analysis settings;
   counts then recalculate at each timeframe's next bar close. `expected_current` is
   `latest_change_id` of `GET /calibration`.
4. `POST /calibration/revert` `{"expected_current": 3}` undoes the newest change (`before` names an
   earlier one, `keep_weights` leaves hand-edited weights alone). `GET /calibration/history` lists
   who applied and undid what.

A calibration is **stale** once the engine version or a setting that decides which counts exist or
how they score differs from the run's: the figures disappear at once, `GET /calibration` says what
changed, and changing it back brings them back. A count or plan made under another engine version
or other swing or wave settings shows none either; one made under other gap settings or timeframes
can, until it is made again.

A run recorded before this version has no record of what price did after each count, so its counts
are left out as `not_recorded`: fit on a run made after deploying.

A fit costs no money beyond the service's few seconds of CPU; the backtest it reads is the
expensive part. A new backtest to check tuned weights by replaying them is another full run.

Migration `20261222002400` sorts before `20261222002600`, so push it with
`supabase db push --include-all`, and do so before deploying the backtest service: the new service
writes columns the migration adds.

`uv run swellchart-backtest fits` works off queued fits alone, and
`swellchart-backtest replay --features DIR` writes a dry run's scoring data to files.
`test_calibration_store_pg.py` needs `SWELLCHART_TEST_DATABASE_URL`.

## CME futures (Databento)

With `DATABENTO_API_KEY` set, the worker also polls Databento's historical API every 15 minutes (at :02,
:17, :32 and :47 UTC) for the active products (`data.cme_products`, default BTC; also ES, ETH, NQ, GC and CL;
`GLBX.MDP3`, `ohlcv-1m`), stores and resamples the new minutes and sends each closed 15m to 1w bar of the continuous series through the same dispatcher as the
crypto feeds. Without a key the worker logs "CME polling off" and `swellchart-data cme` refuses to run
(except `status`).

Every product costs money at Databento; an inactive one costs nothing, has no feed status and raises no
alert. On pay-as-you-go the data ends 8 hours before now. A feed is healthy as long as it has everything the
source offers (`data.cme_max_delay_hours`, 8), and the app says how late the data is. Both settings are read
when the worker starts. Apply migration `20261223000200` to production before the merge
of this code or right at it, not after the deployment: `/instruments`, the worker's feed checks and the daily
brief fail until the column is there (the code that ran before ignores it).

What is stored, from 2017-12-01 (BTC from 2017-12-17):

- `ROOT@cme-continuous`: the unadjusted front month by Databento's volume roll (`ROOT.v.0`), with
  `contract_symbol` on every bar (`ESZ2026`); `contract_roll` has a row for every change.
- `ESZ2026@cme-future`, ...: each contract's own 1m series while it is the front month or the next one
  (`ROOT.v.0` and `ROOT.v.1`), as unwatched instruments listed in `futures_contract`.
- MBT's front month fills the minutes BTC lacks, under the BTC contract of the same expiry, with zero
  volume, and MET does the same for ETH (ether). Each filled minute is in `candle_fill`; MBT and MET
  themselves are never stored, and neither can be named as a product.
- Every data request is estimated first (`metadata.get_cost`, free) and logged in `databento_cost`.
  A backfill run refuses to start, or stops, above `data.cme_backfill_budget_usd` ($25) unless
  `--max-cost` raises it; live polls stop for the month above `data.cme_live_monthly_budget_usd` ($10).
  The worker reads these settings at start.

```sh
cd backend
uv run swellchart-data cme check                       # costs cents: tick sizes and multipliers, latest bars
uv run swellchart-data cme check ES@cme-continuous     # the same for a named product
uv run swellchart-data cme backfill --estimate         # free: the cost per product and in total
uv run swellchart-data cme backfill KEY --max-cost 60  # resumes where it stopped; one UTC week per step
uv run swellchart-data cme backfill KEY --max-total 40 # never above $40 over all backfill runs ever
uv run swellchart-data cme backfill KEY --start 2026-01-01 [--restart]   # --restart buys again
uv run swellchart-data cme status                      # no network
```

**Never run `cme backfill` for BTC or ES again**, and so never without a KEY once they are active: their
histories are bought, the live poll does not move a backfill's progress, and a new run would buy every
polled day a second time. The one exception is the gap after a restore from a backup
([runbook](docs/runbook.md)).

With no KEY, `backfill` and `check` take the active products; a named product may be inactive.
Exit codes: 1 Databento or data failure, 2 usage or no key, 3 over the budget.

### Buying the Bitcoin history

Buy only `BTC@cme-continuous` (with MBT, which fills its gaps), and only up to the total the owner approved:
**$80** for the whole history (the estimate was about $14.80 on 2026-12-23). Every buying command has
`--max-total 20`: before it starts and before each request it adds up everything backfills ever spent
(`databento_cost`, every download attempt counted) and stops before the sum would pass $20. That guard is close
to the expected price, so buying something twice stops early. It may be raised, up to the approved $80, when a
fresh `--estimate` explains why; above $80 ask the owner. `--max-cost 3`
limits one part; the lower limit wins. Do not add products or keys to the loop, and run one backfill at a time.

These figures are Databento's `get_cost` estimates, not the bill. After the first part, compare "spent so far"
with the usage shown in Databento's portal, and stop if they differ clearly.

It is about 4.6 million 1m rows (contracts and continuous series), roughly 800 MB if they were all in
Postgres at once. So it is loaded in nine parts, with the archive run between them: each part adds about 90
to 150 MB, and the archive moves it to Storage. 15m to 1w bars stay (about 100 to 150 MB in the end).

1. Deploy the version with #80 and apply its migration. Do not set the key on Railway yet.
2. In a local shell (session pooler, port 5432, not 6543), with `DATABASE_URL`, `SUPABASE_URL` and
   `SUPABASE_SERVICE_ROLE_KEY` of production set and never printed:

   ```sh
   cd backend
   read -rs DATABENTO_API_KEY && export DATABENTO_API_KEY
   uv run swellchart-archive status                                   # note "database: N MB"
   uv run swellchart-data cme check                                   # cents; stop on MISMATCH
   uv run swellchart-data cme backfill BTC@cme-continuous --estimate  # free
   ```

   Record the exact total in `docs/decisions.md`. Above $20: find out why before raising `--max-total`; above $80: stop and ask the owner.
3. Buy and store it in parts. Every end is a Monday, because the archive deletes whole weeks. The newest part
   is the largest and may need a higher `--max-cost` than 3 (it stops with exit code 3 before buying); its
   price is free to see: `cme backfill BTC@cme-continuous --start 2025-12-29 --estimate`.

   ```sh
   (set -e
   for end in 2018-12-31 2019-12-30 2020-12-28 2021-12-27 2022-12-26 2023-12-25 2024-12-30 2025-12-29; do
     uv run swellchart-data cme backfill BTC@cme-continuous --end "$end" --max-cost 3 --max-total 20
     uv run swellchart-archive run --after-backfill
   done
   uv run swellchart-data cme backfill BTC@cme-continuous --max-cost 3 --max-total 20
   uv run swellchart-archive run --after-backfill)
   ```

   After each part the archive prints the database size. Keep the database from growing by more than about
   300 MB between parts: stop if it is more than that above the size noted in step 2. Run no other backfill
   at the same time.
4. **To resume** after any stop, run the same commands again. Finished parts print "up to date" and cost
   nothing; an unfinished part goes on at the week it stopped. Only a week that was interrupted between the
   download and saving its progress is bought again (about 3 cents). Never use `--restart` or another `--start`.
   "another archive run is in progress" (the nightly one, 03:30 UTC): wait and run the loop again.
   **Exit code 3**: a limit would be passed; the command stopped before buying, and keeps the weeks it already
   stored. Stop there. "spent so far" plus a fresh `--estimate` (which prices only what is left) is what the
   whole purchase will cost: raise a limit only when that explains why, and never `--max-total` above the
   approved $80 without asking the owner.
   **Do not run the loop again once the key is on the worker** (step 6): the live poll does not move the
   backfill's progress, so the last command would buy the polled days a second time.
5. When all parts are in:

   ```sh
   uv run swellchart-data gaps history BTC@cme-continuous --dry-run   # calendar against the data
   uv run swellchart-data gaps history BTC@cme-continuous
   uv run swellchart-data gaps fills BTC@cme-continuous
   uv run swellchart-data gaps seed --dry-run
   uv run swellchart-data gaps seed
   uv run swellchart-data cme status
   uv run swellchart-archive verify
   ```

   Compare with the seed list under Gaps › Statistics (`GET /gaps/reconciliation`). Not earlier: with no 1m
   bars left in Postgres after an old part, `gaps history` and `gaps fills` say "no 1m data, nothing to do".
6. Set `DATABENTO_API_KEY` on the **worker** within 3 days (the poll catches up 3 days at most) and check
   `cme status`: `feed live, data about 8 h late`. If the key is set more than 3 days after the last part,
   first run the loop's last two commands again. Once the feed is live, run these again (free): session
   breaks between the end of the first `gaps history` and the worker's first poll are scanned by neither.

   ```sh
   uv run swellchart-data gaps history BTC@cme-continuous
   uv run swellchart-data gaps fills BTC@cme-continuous
   ```

Bitcoin's spike check reads Binance's and Bybit's minutes from Postgres. The crypto history is loaded and
archived before the CME history, so CME minutes older than 90 days are **not** spike-checked against the
crypto peers. This is an accepted choice.

### Buying the ether history

`ETH@cme-continuous` (with MET, which fills its gaps) needs no code change, only the owner's approval of
its cost: about **$8.92** on 2026-12-27. The history starts on 2021-02-07 (MET's on 2021-12-05). Load the
[ether spot and perpetual history](#ether-spot-and-perpetual) first: ether's gaps and spike check read it.
Always name the key, never use `--restart`, and run no other backfill or deployment at the same time.

1. Apply migration `20261227000400`, restart the worker and redeploy the backtest service. If Settings
   has a stored list of "Gap markets", add `ETH` to it (without it `gaps history` skips ether). Spike
   peers need no change: stored ones merge with the defaults key by key.
2. In a local shell set up as for Bitcoin (step 2 above):

   ```sh
   cd backend
   uv run swellchart-archive status                                   # note "database: N MB"
   uv run swellchart-data cme check ETH@cme-continuous                # cents; stop on MISMATCH
   uv run swellchart-data cme backfill ETH@cme-continuous --estimate  # free
   ```

   **Above $10: stop and ask the owner.** `cme check` must say OK for tick 0.5 and multiplier 50.
3. Buy and store it in parts. `--max-total` counts everything backfills ever spent: $41 is Bitcoin's $14.80,
   S&P 500's $15.85 and ether's $8.92, with about $1.50 to spare. If "spent so far" says otherwise, use it
   plus the fresh estimate plus about $1.50, after the owner agreed.

   ```sh
   (set -e
   for end in 2021-12-27 2022-12-26 2023-12-25 2024-12-30 2025-12-29; do
     uv run swellchart-data cme backfill ETH@cme-continuous --end "$end" --max-cost 3 --max-total 41
     uv run swellchart-archive run --after-backfill
   done
   uv run swellchart-data cme backfill ETH@cme-continuous --max-cost 3 --max-total 41
   uv run swellchart-archive run --after-backfill)
   ```

   Loading 2021 logs "definition has tick_size 0.25": CME raised the step to 0.50 on 2021-12-06. This is
   expected and the load goes on. Resume and exit codes are as for Bitcoin (step 4 above).
4. The gaps:

   ```sh
   uv run swellchart-data gaps history ETH@cme-continuous --dry-run   # calendar against the data
   uv run swellchart-data gaps history ETH@cme-continuous
   uv run swellchart-data gaps fills ETH@cme-continuous
   uv run swellchart-archive verify
   ```

5. **Within 3 days** of the last part (the poll catches up 3 days at most): add `ETH` to Settings ›
   Analysis settings › Data › Active products, keeping the ones there, and restart the worker.
6. Check `cme status` (`ETH@cme-continuous`: `feed live, data about 8 h late`), then run `gaps history`
   and `gaps fills` once more (free). **Do not run the loop of step 3 again.**

To stop paying for ether, take `ETH` out of Active products and restart the worker. The bars stay. Do
this **before** any rollback to a version without ether: the older code refuses the stored settings as a
whole while `ETH` is among the active products.

**Another product later** (NQ, GC, CL): the same steps with its key, after the owner approved its cost.

**Switching to a plan with recent data:** nothing to change; set "Longest normal delay" to 1.

## 1m archive

1m bars older than 90 days live only as monthly Parquet files in the private Storage bucket
`candles-archive`; `candle_archive` records each file with its row count and checksums (spec: Data
layer › Storage). Every night at 03:30 UTC the worker archives complete months, checks each file by
downloading it again, and only then deletes the archived 1m rows from Postgres. It needs
`DATABASE_URL`, `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY`; on a hosted project the first run
creates the bucket (private) and it refuses to run if the bucket is public. Code reads 1m history
of any range, from both places, through `swellchart.data.history.OneMinuteHistory`.

```sh
cd backend
uv run swellchart-archive status
uv run swellchart-archive run           # what the worker does; run it once by hand after a full backfill
uv run swellchart-archive run --after-backfill   # between the parts of a backfill: no 60-minute wait, retries busy partitions
uv run swellchart-archive run BTCUSDT@binance-spot --no-delete
uv run swellchart-archive verify        # download every file and check it
uv run swellchart-archive read BTCUSDT@binance-spot --start 2026-08-01 --end 2026-09-01
```

Its Postgres tests: `SWELLCHART_TEST_DATABASE_URL=... uv run pytest tests/test_archive_pg.py`. Against
the local Storage too (needs `supabase start`, not just the database):
`SWELLCHART_TEST_SUPABASE_URL=http://127.0.0.1:54321 SWELLCHART_TEST_SUPABASE_SERVICE_ROLE_KEY=<from
supabase status> uv run pytest tests/test_archive_supabase.py` with the database URL set as well.
The worker, `swellchart-archive` and `swellchart-data backfill` / `repair` / `cme backfill` need a
direct or **session-mode** database connection (for Supabase: the session pooler on port 5432, not
the transaction pooler on 6543): they hold advisory locks and a `lock_timeout` across statements,
and refuse port 6543 (and a connection that changes server between statements). Every backfill
step and `repair` week holds the archive's backfill lock itself, so a backfill may run at any time.
The retention cutoff is a Monday: a night's run deletes whole weeks, and deletes nothing after a
month it could not finish.

## Session gaps (CME)

The worker finds CME's session breaks and gaps after every CME poll: it rescans the last 7 days of each
profiled series in `gaps.markets` (BTC, ES, NQ, GC, CL, ETH), stores `session_break` and `gap` rows (and a
`gap` event for each new, revised or removed gap, primary or minor) and rebuilds the `1d_session`
bars. The
schedules (session profiles, weekly windows and CME holidays 2017 to 2027) are in the
`session_profiles` migration. The worker loads them at start, so a schedule migration needs a worker
restart.

After a `cme backfill`, run the history once (it writes no events, and by default stops 7 days before the
newest bar: the worker owns that window). Run it before the worker with this code is first deployed,
or the worker's first run writes a `formed` event for every gap of the past 7 days (of those, only
gaps formed in the past 24 hours are alerted):

```sh
cd backend
uv run swellchart-data gaps history --dry-run                  # check the calendar against the data
uv run swellchart-data gaps history [KEY] --start YYYY-MM-DD   # month by month
uv run swellchart-data gaps sessions ES@cme-continuous --start 2026-11-23 --end 2026-11-30
uv run swellchart-data gaps status
```

`history` prints a line per month and lists each anomaly (bars inside a scheduled closure: a wrong
schedule row, see `docs/decisions.md`) and each roll skipped. Exit codes: 1 a run failed, 2 usage.

The worker also tracks how much of every gap has filled: session gaps after each CME poll, FVGs on the
BTC wave series and perpetual in the pipeline on each bar close. Live runs rescan the last 7 days of 1m
bars in Postgres. After `gaps history`, and after a crypto backfill, run once:

```sh
uv run swellchart-data gaps fvg [KEY] [--tf 1h]                # FVGs over the stored history
uv run swellchart-data gaps fills [KEY] [--start YYYY-MM-DD]   # fill state from formation, by month
uv run swellchart-data gaps seed [--dry-run]                   # load the seed list of BTC gap levels
```

`gaps fills` reads 1m bars older than 90 days from the archive (needs `SUPABASE_URL` and
`SUPABASE_SERVICE_ROLE_KEY`; without it, gaps that start before Postgres's 1m bars are listed and left
to a run with the archive). Neither writes events, and both are safe to run while the worker runs.
The worker's next run may write `partial` events for gaps these commands caught up; only those price
entered in the past 24 hours are alerted.

Fill statistics are Kaplan–Meier time-to-fill curves over the computed gaps, with open gaps censored at
the fill watermark: fill rates at 24 h, 7, 30 and 90 days and to date, each with its sample sizes, by
instrument, kind, tier, FVG timeframe, direction and size bucket (`gaps.size_buckets_pct`). `gaps seed`
loads the 14 seed levels as `source = 'seed'` rows (idempotent); the reconciliation report compares each
with the computed BTC session gaps of the same week and works before `gaps seed` has run. The API:

- `GET /gaps`: the ledger, newest first, with filters, size, age, distance from the price and, for BTC
  and ETH CME levels, an approximate spot equivalent. Without `instrument` and `id`, only the watched
  markets, as for the statistics without `instrument`;
- `GET /gaps/stats`: the fill statistics (`group_by`, filters, `curve=true` for the survival curve);
- `GET /gaps/reconciliation`: the seed list against the computed gaps, each level matched, explained or
  unmatched with a reason.

Gaps whose fill state is not computed yet are left out of the statistics and counted as `untracked`: run
`gaps fills` once.

## Copilot

`POST /copilot/chat` answers questions about the app's own analysis with Claude
(`copilot.model`, default `claude-opus-5-5`, and `copilot.effort`) and tools over the API:
the analysis summary, scenarios, gaps and their fill statistics, candles, the asker's own plans
and position sizing. Every price, ratio and percentage in an answer is checked against this
turn's tool results and the question; unmatched numbers trigger one regeneration and are then removed with a
note. Frequencies ("9 in 10", "9/10", "odds are 3 to 2") and a rate written without its sign ("win
rate: 80") are read as percentages (`docs/decisions.md` lists what stays unread). The tools give times to fill in minutes, hours or days, and name
`distance_beyond_invalidation_pct` and `fees_and_slippage_usd`; the API's own fields are unchanged.
A count whose invalidation is at or below zero (wave B of an upward flat or triangle) is shown
everywhere as having no level above zero. The number check is a safety net for ordinary wording, not a proof: it does not read
numbers written as words, and every number the user wrote counts as known
(`docs/decisions.md`). Conversations are stored per user (`GET /copilot/conversations`); each user may send
`copilot.max_messages_per_user_per_day` messages per UTC day (`GET /copilot/usage`), at most two
at a time (429 `chat_in_progress`). A reply is one JSON body and can take a few minutes.
`GET /copilot/conversations/{id}?before=<message id>` pages back through older messages.

`POST /copilot/chat` takes an optional `key` (a UUID the client makes per question). A saved question
with that key is answered again with no model call and nothing counted; while its turn runs, a second
post gets 409 `answer_in_progress`. `GET /copilot/questions/{key}` says `answered` (with the same body
as the chat reply), `running` or `unknown`. Keys are per user. "Running" is known to one API process
only, so run one API process (two would at worst pay twice for a question sent twice at once; it is
still saved once).

The API needs `ANTHROPIC_API_KEY`; without it `POST /copilot/chat` answers 503 and everything
else works. In production, push the schema (`supabase db push`) and set `ANTHROPIC_API_KEY` on
the API service and, for the opening of the daily brief, on the worker (optional).

The 20 scripted questions run offline with a fake model in CI. To run them against the real
model (this costs money):
`cd backend && ANTHROPIC_API_KEY=... SWELLCHART_COPILOT_LIVE=1 uv run pytest tests/test_copilot_scripted.py -s`.
`test_copilot_store_pg.py` needs `SWELLCHART_TEST_DATABASE_URL`.

In the web app the copilot is a panel on the right of every screen (a full-width sheet on phones),
opened from the header or tab bar, from "Explain" on a count, gap or plan, or by typing a question in the
command palette. Explain and the palette only fill the question field: nothing is sent until Send.
Cited counts, gaps and plans are buttons that select the item on the chart. The chat lives in
`web/src/features/copilot`; everything under `panel/` loads on first use.

## Checks

The same checks run in CI (`.github/workflows/ci.yml`; there the database is started by
`.github/scripts/start-local-database.sh`, which reserves its ports and retries, for GitHub runners
only):

```sh
(cd backend && uv run ruff format --check . && uv run ruff check . && uv run mypy src tests && uv run pytest)
(cd web && corepack pnpm format:check && corepack pnpm lint --deny-warnings && corepack pnpm typecheck \
  && corepack pnpm test && corepack pnpm build && corepack pnpm bundle:check \
  && corepack pnpm build-storybook --quiet)
(cd web && corepack pnpm visual:docker)   # screenshots, in the Playwright image CI uses (Docker)
supabase db start && supabase db lint --schema public,private --level warning --fail-on error
(cd web && corepack pnpm e2e)             # the whole app, needs `supabase start` (below)
```

### End-to-end run

`pnpm e2e` builds the web app against the local Supabase, starts that build and the API, and runs
`web/e2e` in Playwright's Chromium (`pnpm exec playwright install chromium` once): invitation,
first sign-in with TOTP, settings, a plan from live event to closed journal, removal. It needs
`supabase start` (the database alone is not enough: sign-in and Realtime are used). It writes
synthetic candles and accounts `e2e-*@example.com` to the local database
(`backend/tests/e2e_seed.py`, which refuses any other) and removes them afterwards. No exchange,
model or Telegram is called: the browser cannot resolve the exchanges' stream hosts. Local Supabase limits sign-ins to 30 per 5 minutes, so do not loop it.

The repository tests (`backend/tests/test_*_pg.py`) need a database and are skipped
without one. With `supabase db start` running, and the pgTAP tests alongside:

```sh
supabase test db
(cd backend && SWELLCHART_TEST_DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:54322/postgres \
  uv run pytest tests/test_*_pg.py)
```

`backend/tests/isolation.py` says what is personal and what is shared: each route, table, event
type and copilot tool. The `test_isolation_*.py` tests fail on anything new that is not named there,
and call every personal route as a second member.

## Visual tests

Playwright takes screenshots of the Storybook stories (the app shell at phone, tablet and desktop widths,
the loading, empty and error states, the notification tray, a bottom sheet, the chart with its panes, overlays
and states, the gap ledger, statistics, inspector and gap overlays,
the plans screen, plan details, the risk ruler, the plans drawer and the plan overlay, the 2 × 2 timeframe grid, replay, the phone timeframe strip, the copilot panel,
the backtests, their reports, calibration, the calibrated figures, the Bybit account screen and the confirming of its trades,
its positions on the chart, the position box and warnings of a plan, the equity source, the road maps screen,
their details and form, the road map on the chart, the engine's view of a road map stage, the context card, the releases and the readings on the chart, the news screen and drawer tab, the news marks and their card), in both themes and once in the colour-blind palette. The stories need no API or sign-in. The baselines are in
`web/visual/__screenshots__`.

- Baselines are made only inside the Playwright image that CI uses, so the pixels match:
  `cd web && corepack pnpm visual:update` (needs Docker; builds Storybook, runs `--workers=2`).
  Review every changed PNG before committing it.
- `corepack pnpm visual:docker` checks against the baselines in that image. CI runs the same in its
  `visual` job; when it fails, the job uploads a `playwright-report` artifact with the differences.
- Always `--workers=2`: the machines are small.

### Texts that touch

`corepack pnpm visual:text` opens every story at 390 and 1440 px, and the dense chart stories
(`Chart/Dense`, every layer on) also at 360, 768, 1280 and 1920 px and zoomed in and out, in the same
Playwright image (needs Docker). A story that forces the desktop layout or the desktop drawer carries
the story tag `desktop-only` and is not opened at 390 px: the app never shows that layout in a
phone's window. A story of the phone's layout carries `phone-only` and is opened at 390 px only.
It reads every text on the page and on the chart's canvases, and
finds:

| Rule | It fails when |
| --- | --- |
| R1 | two visible texts overlap by more than 1 px across and 1.5 px down |
| R2 | a text ends outside its clipping parent or its canvas, and no parent has `data-scrolls`; a list that scrolls up and down excuses only a line it can bring into sight as a whole |
| R3 | a number stands alone: no `dt` before its `dd`, no column or row head, not in an axis (`data-axis`), `time`, `kbd` or `input`, and no word of three letters beside it (12 px) or right above it (6 px). On the chart: not on an axis and not a wave number of the main count |
| R4 | a text is smaller than 12 px |
| R5 | the page scrolls sideways |

Text under an open sheet, dialog, panel or sticky bar does not count, nor does text for screen
readers or inside a closed `details`. CI runs the same in its `text` job, in two shards.

- No story may show the old names "Scenario", "Inv" or "T1". The stories still to be renamed are
  listed in `web/visual/text/old-words.ts`; that list only gets shorter.
- `web/visual/text-known.json` holds what is found today, one line per story, width, rule and text:
  for R1 the pair of texts, for R2 and R3 the text, each with how often; R4 and R5 are numbers. It
  holds no places or sizes. A run fails on anything the list does not have, or has less often, even
  when there is less in all. It names the new findings and boxes them in a picture (in
  `web/test-results` and the report). It also fails when something listed is gone and nothing is
  new. So the list only gets shorter.
- After fixing findings: `corepack pnpm visual:text:update` rewrites the list and prints every entry
  it added. Add none without saying why in the pull request.
- A text that changes (another fixture price, a renamed label) is a new entry and a gone one: update,
  and check in the output that the added lines are the old findings under their new text.
- A new story starts with no findings. It needs no entry anywhere.
- Limits: the value of an `input` and `::before` or `::after` text are not read. On a canvas, text
  painted over by an opaque plate still counts as touching, so code must leave such a text out rather
  than paint over it. Inside a list that scrolls on its own, only what shows is compared for
  overlaps. A wave number is known by its pill's height (18 px, `visual/text/record.ts`).

## Chart performance

`cd web && corepack pnpm perf:chart` builds Storybook and runs `visual/perf.spec.ts` in the Playwright
image on the real clock (not the fake one the screenshots use): 55,000 15m bars with 300 CME gaps, 200 FVGs, 1,000 pivots and one trade plan drawn on them, with the default
panes and then with every pane on. It pans and zooms down to 0.5 px a bar for 4 s without ticks, then
applies live ticks on a still view, then patches an older bar with and without conflation, and prints
`CHART_PERF {...}`. Only the pan and zoom frames are gated (at most 80% of frames over 25 ms, p95 at most 50 ms; the
median sits on the 16.7 ms vsync cliff, so it is not gated); the cost of a tick (`setData` and the
frame that paints it) and of an older-bar patch is recorded. A tick's cost is Lightweight Charts
rebuilding each updated series over all loaded bars, so the chart pushes only the candles on a tick
and the other series every 5 s (a tick still paints for about 40 ms, and a push of all series for
up to about 190 ms, with 55,000 bars). The same benchmark runs by hand from the "Chart/Performance" story.
Numbers are in `docs/decisions.md`. It is not part of CI (a software renderer on a shared runner says
little about a phone): run it before merging a change to the chart or an overlay.

To see where a panning frame's time goes, build Storybook with source maps and run the profile, which
pans by script and by dragging the pointer, with each overlay alone (`?layer=` on the story) and all
of them:

```sh
cd web && CHART_PROFILE=1 corepack pnpm exec storybook build --quiet \
  && sh scripts/playwright-docker.sh env CHART_PERF=1 CHART_PROFILE=1 \
     node node_modules/@playwright/test/cli.js test --workers=1 visual/perf.spec.ts -g profile
```

`CHART_LAYERS` (such as `none,all`) and `CHART_ROUNDS` narrow it.

## Load time

- `pnpm bundle:check` (after `pnpm build`, and in CI) adds up what every visit downloads before the
  app can run, gzipped: the entry script, its preloads and the stylesheet. The budget is in
  `scripts/bundle-size.mjs`; raise it only on purpose. It also fails when a build has more hashed files
  than the service worker keeps (`public/sw.js`).
- `pnpm perf:load` (after `pnpm build`) runs Lighthouse 5 times on `/sign-in` (mobile, performance
  only) and prints the median and the spread. `node scripts/lighthouse.mjs <dir> <dir>` compares
  builds, their runs taking turns. It serves over HTTP/2 as the host does, with a certificate made for
  the run (needs `openssl`).
- `E2E_LIGHTHOUSE=1 pnpm e2e lighthouse` does the same for the signed-in chart (needs
  `supabase start`); `E2E_LIGHTHOUSE_DIRS` compares builds.
- `E2E_LIGHTHOUSE=1 pnpm e2e load` times, on a slowed phone, the sign-in form for a signed-out visitor
  and the first candles of a member's chart (`e2e/load.spec.ts`).
- `PERF_THROTTLING=devtools` with either really slows the network and the processor. Check any change
  to what is loaded with it too: in one trial Lighthouse's default, simulated throttling did not see
  108 kB of script leave the sign-in page.

Lighthouse is not in CI: its runs differ by more than the gains that count. Numbers are in
`docs/decisions.md` and `docs/definition-of-done.md`.

## Grid performance

`cd web && corepack pnpm perf:grid` builds Storybook and runs `visual/perf-grid.spec.ts` the same way
for the 2 × 2 timeframe grid: four charts (50,000 bars on 1h and 4h, 7,000 on 1d, 1,000 on 1w) in
one page. It pans all four for 4 s, sweeps the shared crosshair, and steps replay forward and back
one step a frame, then prints `GRID_PERF {...}` and the JS heap. Gated: pan (at most 80% of frames
over 25 ms, p95 at most 75 ms), crosshair p95 at most 50 ms, replay forward p95 at most 75 ms,
backward at most 150 ms, heap at most 400 MB. The same runs by hand from the "Chart/Grid
performance" story (`window.__gridBench.run({ mode })`). Numbers are in `docs/decisions.md`.

## Schema changes

Add a migration with `supabase migration new <name>`, apply it locally with `supabase db reset`, and
keep `backend/src/swellchart/domain.py` in step with any changed check constraint. Push to the hosted
project as the [runbook](docs/runbook.md#release) says (plain `supabase db push` is local).
