# Runbook

How to run Swellchart in production: release it, set it up again, back it up, and what to do when
something is wrong. How things work is in the [README](../README.md); this file holds the commands.

Each block says where it comes from:

- **[tried locally]**: run as written against the local stack, on the date in
  [decisions.md](decisions.md).
- **[platform docs]**: from the platform's own documentation or CLI help, not run here.

Nothing here holds a secret, a project id or a host name. Put yours where `<...>` stands.

## What runs where

| Service | Platform | Source | How it deploys |
| --- | --- | --- | --- |
| Web app | Vercel | `web/` | by itself on a merge to `main` |
| API | Railway | `backend/`, `swellchart-api` | by itself on a merge to `main` |
| Worker (exactly one replica) | Railway | `backend/`, `swellchart-worker` | by itself on a merge to `main` |
| Backtest | Railway, `swellchart-backtest` | `backend/`, `swellchart-backtest drain` | by hand: `railway up` ([README](../README.md#backtests)) |
| Database, Auth, Realtime | Supabase | `supabase/migrations/` | by hand: `supabase db push` |
| Storage: `candles-archive`, `backtest-features` | Supabase | | created by the app on first use |

The Railway settings of each service are in the [README](../README.md#railway-services).

## Variables per service

The names are those of [`env.py`](../backend/src/swellchart/env.py) and
[`env.ts`](../web/src/lib/env.ts); [`.env.example`](../.env.example) explains each. API, worker and
backtest variables are Railway's, the web app's are Vercel's.

| Variable | Service | Secret | Where it comes from | Without it |
| --- | --- | --- | --- | --- |
| `DATABASE_URL` | API, worker, backtest | yes | Supabase › Connect: **session** pooler (port 5432) or direct. The worker refuses port 6543 | nothing runs |
| `SUPABASE_URL` | API, worker, backtest | no | Supabase › API | no sign-in; no Storage |
| `SUPABASE_SERVICE_ROLE_KEY` | API, worker, backtest | yes | Supabase › API keys | Members answers 503; no 1m archive; no scoring files |
| `SUPABASE_JWT_SECRET` | API | yes | only for a project that still signs with HS256 | such tokens are refused |
| `SUPABASE_JWT_ISSUER` | API | no | only when the issuer is not `SUPABASE_URL` + `/auth/v1` | |
| `REQUIRE_MFA` | API | no | leave unset (true) | TOTP is required |
| `CORS_ORIGINS` | API | no | the web app's address, as a JSON list | the browser refuses every call |
| `ANTHROPIC_API_KEY` | API; worker (optional) | yes | Anthropic console | copilot answers 503; the daily brief has no opening (**unset on the worker today**) |
| `TELEGRAM_BOT_TOKEN` | worker | yes | @BotFather | no alerts |
| `WEB_APP_URL` | worker | no | the web app's address | alerts without links |
| `HEALTHCHECK_PING_URL` | worker | yes | Healthchecks.io | nobody is told that the worker stopped (**unset today**) |
| `DATABENTO_API_KEY` | worker | yes | Databento | no CME data (**unset today**) |
| `BYBIT_KEY_SEAL_PUBLIC_KEY` | API | no | `swellchart-admin bybit keygen` | no Bybit key can be saved. Set the worker's private key first ([README](../README.md#bybit-account)) |
| `BYBIT_KEY_SEAL_PRIVATE_KEY` | worker, **never the API** | yes | the same pair; keep a copy with the backup passphrase | account sync is off; a lost or mismatched one makes every member paste their key again |
| `WORKER_OUTBOUND_IPS` | API | no | the worker's static outbound addresses, as a JSON list | Settings has no address for members to bind their key to |
| `BINANCE_API_URL` | worker | no | only if Binance answers HTTP 451 | |
| `BACKTEST_WORKERS`, `BACKTEST_CHUNK_MAX_RSS_MB` | backtest | no | 4 and 1536 | the same |
| `VITE_SUPABASE_URL` | web | no | Supabase › API | no sign-in |
| `VITE_SUPABASE_ANON_KEY` | web | no, public | Supabase › API keys | no sign-in |
| `VITE_API_URL` | web | no | the API's public address | no data |

## Release

1. **Does the pull request add a migration?** Then it goes to the database first, or right after
   the merge and before the new API is up. It must be safe with the old code running, as the old
   services keep running until the new ones are up.

   | Safe with the old code | Not safe: split it over two releases |
   | --- | --- |
   | a new table; a new nullable column, or one with a default | dropping or renaming a table or column |
   | a new index; a constraint the old code already satisfies | `not null` without a default; a tighter check; a new type |

2. Push it, from a clean checkout of the pull request's branch or of `main`. Plain
   `supabase db push` goes to the **local** database: name the target.

   ```sh
   # [platform docs] The session pooler's address (port 5432), from Supabase › Connect.
   read -rs DB_URL            # postgresql://...:<password>@<pooler host>:5432/postgres
   supabase db push --include-all --remote="$DB_URL" --dry-run     # read the list
   supabase db push --include-all --remote="$DB_URL"
   unset DB_URL
   ```

   `--include-all` is needed when a migration sorts before one already applied.

3. Merge. Web, API and worker deploy by themselves within about 2 minutes.
4. Check:
   - `curl -fsS https://<api host>/health` answers `ok`, with the `engine_version` of the release.
   - The newest deployment of the API and of the worker is newer than the merge (Railway ›
     Deployments). Once, Railway did not start one:

     ```sh
     # [platform docs]
     railway redeploy --service <name> --commit <sha>
     ```
   - The worker's log (`railway logs --service <name>`) shows no errors and the minute polls.
   - Sign in, and open the chart.
5. Changes to the planner, waves, gaps, data or backtest code also need the backtest service:
   upload it by hand from `backend/` ([README](../README.md#backtests)). Not while a run is
   `running`.

## Rollback

- **Web:** Vercel › Deployments › the previous one › Instant Rollback.
- **API, worker:** Railway › Deployments › the previous one › Redeploy, or
  `railway redeploy --service <name> --commit <previous sha>`. **[platform docs]**
- Then revert the commit on `main`: the next merge would deploy it again.
- **Migrations are not rolled back.** Write a new migration that undoes what has to be undone.
- The backtest service: upload the previous commit (`git archive <sha>:backend`, as in the README).

## Supabase from nothing

1. Create the project in a European region (London today).
2. Push every migration (as above; a new project needs no `--include-all`).
3. Authentication:
   - Sign-ups **off** (Providers › Email). Invitations are made by the app.
   - MFA: TOTP **on**.
   - Minimum password length **12**.
   - URL configuration: the site URL is the web app's address.
4. Check what the migrations set up:

   ```sql
   -- [tried locally] Realtime sends the events: one row, public.event
   select schemaname, tablename from pg_publication_tables where pubname = 'supabase_realtime';
   -- the monthly partitions are kept ahead; after an hour there are successful runs
   select jobname, schedule, active from cron.job;
   select status, start_time from cron.job_run_details order by start_time desc limit 5;
   ```

5. Storage: `candles-archive` and `backtest-features` are created private on first use. Check that
   neither is public: `select id, public from storage.buckets;`
6. Set the [variables](#variables-per-service), deploy, then invite the first admin and load the
   history ([README](../README.md#market-data)).

## Members

First admin, invite, reset sign-in and remove: [README](../README.md#users). Against production
the commands need the API's variables, for example
`railway run --service <api> uv run swellchart-admin list` from `backend/`. **[platform docs]**

- A trader is invited, reset and removed in Settings › Members too.
- After removing an **admin** who ran backtests, delete their scoring files by hand: Supabase ›
  Storage › `backtest-features` › the folder named after their user id.

## Telegram and Healthchecks.io

Telegram: [README](../README.md#telegram-alerts). The token goes on the worker only, and only one
worker may poll a bot.

Healthchecks.io tells you that the worker itself is down: create a check with a **period of 1
minute** and a **grace time of 9 minutes**, add Healthchecks' **own** Telegram integration (not
this app's bot), and set its ping URL as `HEALTHCHECK_PING_URL` on the worker.

## Backups

**On the Pro plan** Supabase makes a backup every day and keeps 7 (Database › Backups, restore
from there). **On the free plan there is none.** Neither covers Storage, so the archive bucket needs
its own copy, and a project that is lost takes its backups with it. So the backup by hand stays the
second line: weekly, and before a risky migration.

What it holds: everything in the schemas `public` and `private` except the candle bars, and the
accounts (`auth.users`, identities and authenticators). Candles can be fetched again. Members' Bybit
keys are in it sealed: after a restore they open only with the same `BYBIT_KEY_SEAL_PRIVATE_KEY`.

**The files hold password hashes and authenticator secrets.** They are encrypted as they are made
(no plain file is written). Keep them on your own computer, not on a shared server, and keep the
passphrase somewhere else.

### Back up

You need Docker and `gpg`. The connection is the **session** pooler's (port 5432).

```sh
# [tried locally] bash. The password is typed, never part of a command line.
set -o pipefail
export PGHOST=<session pooler host> PGPORT=5432 PGUSER=<user> PGDATABASE=postgres
read -rsp 'Database password: ' PGPASSWORD && export PGPASSWORD
export GPG_TTY=$(tty)
PG="docker run --rm -i ${PGNET:-} -e PGHOST -e PGPORT -e PGUSER -e PGPASSWORD -e PGDATABASE postgres:17-alpine"
day=$(date +%F)

$PG pg_dump --format=custom --data-only \
  --schema=public --schema=private \
  --exclude-table-data-and-children=public.candle \
  | gpg --symmetric --cipher-algo AES256 -o "swellchart-data-$day.gpg"

$PG pg_dump --format=custom --data-only \
  --table=auth.users --table=auth.identities --table=auth.mfa_factors \
  | gpg --symmetric --cipher-algo AES256 -o "swellchart-auth-$day.gpg"

# Read both back: each lists its tables, or the backup is no good.
for f in swellchart-data-$day.gpg swellchart-auth-$day.gpg; do
  gpg -qd "$f" | docker run --rm -i postgres:17-alpine pg_restore --list | grep -c 'TABLE DATA'
done
```

`pg_dump` warns about circular foreign keys on `calibration`; that is expected, the restore turns
foreign keys off.

`PGNET` is empty for a hosted project; for the local stack it is
`--network supabase_network_swellchart`, with `PGHOST=supabase_db_swellchart`.

The archived 1m files (check them first; the copy is not automatic):

```sh
(cd backend && uv run swellchart-archive verify)          # with the worker's variables
supabase link --project-ref <ref>                         # [platform docs]
supabase storage cp -r ss:///candles-archive ./candles-archive --remote --experimental
```

`storage cp` was tried against the local stack, without `--remote` (local is its default).

### Restore

Into a **new** project (or a reset local database) whose migrations are applied, and that nobody
has signed in to yet. The script refuses a database that has accounts. Candle bars stay empty.

```sh
# [tried locally] bash, with the variables of "Back up" set to the NEW project. Nothing is committed
# unless every file could be decrypted and read.
set -o pipefail
data=swellchart-data-<date>.gpg auth=swellchart-auth-<date>.gpg
sql() { gpg -qd "$1" | docker run --rm -i postgres:17-alpine pg_restore --data-only -f -; }
{
  cat <<'SQL'
begin;
set session_replication_role = replica;  -- foreign keys and triggers off while rows go in
do $$ begin
  if exists (select 1 from auth.users) then
    raise exception 'this database has accounts: restore only into a new project';
  end if;
end $$;
-- Empty what the migrations filled.
select 'truncate ' || string_agg(format('%I.%I', schemaname, tablename), ', ')
  from pg_tables where schemaname in ('public', 'private') \gexec
SQL
  sql "$auth" && sql "$data" && echo 'commit;'
} | $PG psql -v ON_ERROR_STOP=1 -q -o /dev/null
```

A refusal shows the error and then `broken pipe`, and nothing is changed.

Then:

1. Check the row counts, per member:
   `select u.email, count(p.id) from auth.users u left join trade_plan p on p.user_id = u.id group by 1;`
2. Sign in as yourself, with your password and authenticator code. A new project has new token
   keys, so everyone signs in again. If codes are refused, Supabase encrypted the authenticator
   secrets with the old project's key: reset the member's sign-in (`swellchart-admin reset`).
3. Storage: copy the archive back (`supabase storage cp -r ./candles-archive ss:///candles-archive
   ...`) and run `swellchart-archive verify`. **Without a copy**, first
   `delete from candle_archive;`, so that nothing looks for files that are gone.
4. Fetch the candles again, from the start, then the gaps ([README](../README.md#market-data),
   [session gaps](../README.md#session-gaps-cme)):
   `uv run swellchart-data backfill --restart`. The restored progress rows say the history is
   already there, so `--restart` matters.

The steps after the restore script (archive, backfill, a worker on the restored data) have not been
rehearsed.

## Limits

| | Free | Pro |
| --- | --- | --- |
| Database traffic a month | 5 GB | 250 GB |
| Database size | 500 MB, then **read-only** | 8 GB disk included |
| Daily backups | none | 7 days |

```sql
-- [tried locally]
select pg_size_pretty(pg_database_size(current_database()));
select c.oid::regclass, pg_size_pretty(pg_total_relation_size(c.oid))
  from pg_class c where c.relkind = 'r' order by pg_total_relation_size(c.oid) desc limit 10;
select bucket_id, count(*), pg_size_pretty(sum((metadata->>'size')::bigint))
  from storage.objects group by 1;
```

The worker reads about 0.8 GB a day since #78 (issue #75 has the table and how to measure it).

Near the size limit:

- 1m bars older than 90 days belong in the archive: `swellchart-archive status`, then `run`. The
  nightly run is at 03:30 UTC. After trimming, a partition that is busy for a second is compacted
  the next night, so the size can fall a day late.
- Shorten `data.one_minute_days_in_postgres` (Settings › Analysis), or upgrade the plan.

The archive has no second copy unless you make one.

## When something is wrong

| Symptom | How to see it | What to do |
| --- | --- | --- |
| **Feed stale** (banner in the app, alert to admins) | worker log: `Feed ... is stale`; `uv run swellchart-data status`; `select * from feed_status` | It recovers by itself and fills the last 72 h of holes. `swellchart-data check` shows whether the exchange answers from here. For an older hole: `swellchart-data repair <key> --start <date>`. A Binance HTTP 451: `BINANCE_API_URL`. |
| **Bybit `retCode 10006`** ("Too many visits") | worker log | The outgoing address is shared and someone else used up the limit. The poll is tried again within its minute and no bar is lost. Act only if it lasts for hours: redeploy the worker, which may get another address. |
| **Worker silent** | Healthchecks alert; no new log lines | Railway › the worker's deployments and logs; redeploy. Keep **one** replica. Holes of the last 72 h are filled on restart. |
| **Alerts do not arrive** | Settings › Telegram: the recent alerts and what happened to each | `dropped` or `suppressed` says why (quiet hours, a repeat, an outdated feed message). Not linked: link again. Nothing at all: `TELEGRAM_BOT_TOKEN` on the worker, its log, and no second worker on the same bot. |
| **A member is locked out** | | Settings › Members › Reset sign-in; an admin: `swellchart-admin reset <user id>`. "No access": they are not a member, invite them. |
| **Copilot answers 503** | the copilot panel | `ANTHROPIC_API_KEY` is missing on the API. |
| **Copilot "used today's messages"** (429) | the panel's counter | Resets at 00:00 UTC. The cap is `copilot.max_messages_per_user_per_day` (Settings › Analysis). |
| **A backtest hangs** | Backtests screen or `GET /backtests/{id}`; `select id, status, heartbeat_at from backtest_run order by id desc limit 5` | A run with no heartbeat for 10 minutes is taken up again by the next service start (every 5 minutes), at most 3 times. To give up: `POST /backtests/{id}/cancel`. A year takes hours: check `heartbeat_at` before deciding it hangs. |
| **Database full / read-only** | writes fail: `cannot execute ... in a read-only transaction` | See [Limits](#limits). Upgrade the plan, or free space after `set default_transaction_read_only = off;` in your session. **[platform docs]** |
| **A release did not arrive** | `/health`, the deployment list | `railway redeploy --service <name> --commit <sha>`. |
