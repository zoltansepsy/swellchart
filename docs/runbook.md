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
| `DATABENTO_API_KEY` | worker | yes | Databento | no CME data |
| `TREE_NEWS_ENABLED` | worker | no | set by the owner ([Tree News](#tree-news)) | no connection to Tree News |
| `TREE_NEWS_API_KEY` | worker, **never the API** | yes | sign in at news.treeofalpha.com with Discord; the account tab shows it | the connection is made without a login |
| `CALENDAR_CONTACT_EMAIL` | worker | no | an address you choose; sent to www.bls.gov only | BLS gets no contact address; if it refuses, CPI and jobs dates are loaded by hand |
| `BYBIT_KEY_SEAL_PUBLIC_KEY` | API | no | `swellchart-admin bybit keygen` | no Bybit key can be saved. Set the worker's private key first ([README](../README.md#bybit-account)) |
| `BYBIT_KEY_SEAL_PRIVATE_KEY` | worker, **never the API** | yes | the same pair; keep a copy with the backup passphrase | account sync is off; a lost or mismatched one makes every member paste their key again |
| `BYBIT_RELAY_ADDRESS`, `_PORT`, `_USER`, `_HOST_KEY` | worker | no | the relay's setup ([README](../README.md#a-relay-with-a-fixed-address)); port and user have defaults | all empty: Bybit is called directly; only some set: account sync is off |
| `BYBIT_RELAY_PRIVATE_KEY` | worker, **never the API** | yes | the same setup; needs no backup, make a new one | with another `BYBIT_RELAY_*` set, account sync is off |
| `WORKER_OUTBOUND_IPS` | API | no | the worker's static outbound addresses, or the relay's address, as a JSON list | Settings has no address for members to bind their key to |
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
6. **A new installation only:** set the [variables](#variables-per-service), deploy, then invite
   the first admin and load the history ([README](../README.md#market-data)). To bring back a lost
   project, do **not** go on here: a database with accounts refuses the restore. Follow
   [After losing the project](#after-losing-the-project).

## Commands against production

`swellchart-admin`, `swellchart-data` and `swellchart-archive` read their variables from the
environment, else from `.env`: run plainly, they work on your **local** setup. For production give
them the service's variables, from `backend/`:

```sh
# [platform docs]
railway run --service <api> uv run swellchart-admin list
railway run --service <worker> uv run swellchart-data status
railway run --service <worker> uv run swellchart-data releases status
railway run --service <worker> uv run swellchart-archive status
```

## Members

First admin: `swellchart-admin invite <email> --admin`
([README](../README.md#local-development)). Invite, reset sign-in and remove:
[README](../README.md#users). Against production: as [above](#commands-against-production).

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

What it holds, in three files: everything in the schemas `public` and `private` except the candle
bars; the accounts (`auth.users`, identities and authenticators); and the **CME candle bars**, which
are bought from Databento. Crypto candles can be fetched again from the exchanges. Members' Bybit
keys are in it sealed: after a restore they open only with the same `BYBIT_KEY_SEAL_PRIVATE_KEY`.

**The files hold password hashes and authenticator secrets.** They are encrypted as they are made
(no plain file is written). Keep them on your own computer, not on a shared server, and keep the
passphrase somewhere else.

### Back up

You need Docker and `gpg`. The connection is the **session** pooler's (port 5432). Run it in the
folder the backups go to, outside the repository. The file names carry the commit that production
runs, which a restore needs.

```sh
# [tried locally] bash. The password is typed, never part of a command line.
set -o pipefail
export PGHOST=<session pooler host> PGPORT=5432 PGUSER=<user> PGDATABASE=postgres
read -rsp 'Database password: ' PGPASSWORD && export PGPASSWORD
export GPG_TTY=$(tty)
# No -i here: with it, Docker reads the keyboard and eats the passphrase you type into gpg.
PG="docker run --rm ${PGNET:-} -e PGHOST -e PGPORT -e PGUSER -e PGPASSWORD -e PGDATABASE postgres:17-alpine"
repo=<path of your checkout>
git -C "$repo" fetch -q origin && commit=$(git -C "$repo" rev-parse --short origin/main)   # production's
name="$(date +%F)-$commit"
# The database must have every migration of that commit, or a restore would lose what they add.
missing=$(comm -23 <(git -C "$repo" ls-tree --name-only "$commit" supabase/migrations/ | sed 's|.*/||; s|_.*||' | sort) \
  <($PG psql -Atc 'select version from supabase_migrations.schema_migrations' | sort))

if [ -n "$missing" ]; then
  echo "NOT BACKED UP: push these migrations of $commit first:" $missing
else
  $PG pg_dump --format=custom --data-only \
    --schema=public --schema=private \
    --exclude-table-data-and-children=public.candle \
    | gpg --symmetric --cipher-algo AES256 -o "swellchart-data-$name.gpg"

  $PG pg_dump --format=custom --data-only \
    --table=auth.users --table=auth.identities --table=auth.mfa_factors \
    | gpg --symmetric --cipher-algo AES256 -o "swellchart-auth-$name.gpg"

  # The CME bars: pg_dump cannot pick rows. The last line, \. , is written only if all went well.
  { $PG psql -qc "copy (select c.* from candle c join instrument i on i.id = c.instrument_id
      where i.key like '%@cme-%' order by c.instrument_id, c.tf, c.ts_open) to stdout" && echo '\.'; } \
    | gpg --symmetric --cipher-algo AES256 -o "swellchart-cme-$name.gpg"

  # Read all three back to the end. Each must say "ok"; anything else is no backup: make it again.
  for f in "swellchart-data-$name.gpg" "swellchart-auth-$name.gpg"; do
    gpg -qd "$f" | docker run --rm -i postgres:17-alpine pg_restore --data-only -f /dev/null \
      && echo "$f: ok" || echo "$f: NOT A BACKUP"
  done
  f="swellchart-cme-$name.gpg"
  [ "$(gpg -qd "$f" | tail -n 1)" = '\.' ] && echo "$f: ok" || echo "$f: NOT A BACKUP"
fi
```

Take it **before** you push a new migration and before you **merge** a pull request with one.

`pg_dump` warns about circular foreign keys on `calibration`; that is expected, the restore turns
foreign keys off.

`PGNET` is empty for a hosted project; for the local stack it is
`--network supabase_network_swellchart`, with `PGHOST=supabase_db_swellchart`.

### Copy the archive

The archived 1m files are not in the database backup, and the copy is not automatic. Each copy gets
its own dated folder:

```sh
(cd backend && railway run --service <worker> uv run swellchart-archive verify)   # [platform docs]
supabase link --project-ref <ref>                                                # [platform docs]
# [tried locally, without --remote: local is its default]
supabase storage cp -r ss:///candles-archive "./candles-archive-$(date +%F)" --remote --experimental
```

### Restore

Into a **new** project (or a reset local database) that nobody has signed in to yet; the script
refuses a database that has accounts. Crypto candle bars stay empty.

**The database must be at the backup's migrations, not newer:** the restore empties every table, so
rows that a later migration added would be lost without a word. The commit is in the file name. Push
its migrations from a second checkout, so that this file stays open as it is:

```sh
# [platform docs] DB_URL as under "Release"; the NEW project.
git -C "$repo" worktree add ../swellchart-restore <commit>
(cd "$repo/../swellchart-restore" && supabase db push --remote="$DB_URL")
```

(Locally: `supabase db reset` from that checkout.) Then restore:

```sh
# [tried locally] bash, with the variables of "Back up" set to the NEW project. Nothing is committed
# unless every file could be decrypted and read.
set -o pipefail
data=swellchart-data-<date>-<commit>.gpg auth=swellchart-auth-<date>-<commit>.gpg
cme=swellchart-cme-<date>-<commit>.gpg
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
  sql "$auth" && sql "$data" && echo 'copy public.candle from stdin;' && gpg -qd "$cme" && echo 'commit;'
} | ${PG/--rm/--rm -i} psql -v ON_ERROR_STOP=1 -q -o /dev/null \
  && echo restored || echo "NOT RESTORED, nothing changed"       # psql reads from the pipe
```

It ends with `restored`, or with `NOT RESTORED, nothing changed` under the error. Of the candle bars
only CME's come back.

Afterwards push the migrations that came after the backup, from the main checkout
(`supabase db push --include-all --remote="$DB_URL"`; locally `supabase migration up
--include-all`), and `git -C "$repo" worktree remove ../swellchart-restore`.

### After losing the project

In this order:

1. [Supabase from nothing](#supabase-from-nothing), steps 1 to 5, with step 2 as under "Restore"
   (the backup's commit). **Invite nobody.**
2. [Restore](#restore), then push the later migrations.
3. Copy the archive back. Uploading file by file puts each at the path the database expects,
   whether the bucket is new, empty or already holds files (the first lines make it, private, if it
   is missing):

   ```sh
   # [tried locally, without --remote] bash, from inside the dated folder of the copy
   ref=<ref of the NEW project>; url=https://$ref.supabase.co
   read -rs KEY                                   # its service role key
   printf 'header = "Authorization: Bearer %s"\nheader = "apikey: %s"\n' "$KEY" "$KEY" |
     curl -sS --config - -H 'Content-Type: application/json' "$url/storage/v1/bucket" \
       -d '{"id":"candles-archive","name":"candles-archive","public":false}'; echo   # "already exists" is fine
   find . -type f | sed 's|^\./||' | while read -r f; do
     supabase storage cp "$f" "ss:///candles-archive/$f" --remote="$ref" --experimental </dev/null
   done
   unset KEY
   ```

   `409 Duplicate` means that file is there already: its name carries its checksum, so it is the same
   one. **Without a copy**, run `delete from candle_archive;` instead, so that nothing looks for files
   that are gone.
4. Set the new project's variables on the API, the worker and the backtest service.
   `BYBIT_KEY_SEAL_PRIVATE_KEY` must be **the same as before, and set before the worker starts**: a
   worker with another private key **deletes** members' stored keys, and putting the right one back
   afterwards does not bring them back. Then, with the new project's variables, run
   `swellchart-archive verify`.
5. Deploy. Point the web app at the new project (`VITE_SUPABASE_URL`, `VITE_SUPABASE_ANON_KEY` on
   Vercel) and redeploy it: the values are built into it.
6. Check the row counts, per member:
   `select u.email, count(p.id) from auth.users u left join trade_plan p on p.user_id = u.id group by 1;`
7. Sign in as yourself, with your password and authenticator code. A new project has new token
   keys, so everyone signs in again. If codes are refused, Supabase encrypted the authenticator
   secrets with the old project's key: reset the member's sign-in (`swellchart-admin reset`).
8. Fetch the crypto candles again, from the start, then the gaps
   ([README](../README.md#market-data), [session gaps](../README.md#session-gaps-cme)):
   `swellchart-data backfill --restart`. The restored progress rows say the history is already
   there, so `--restart` matters. CME bars came back with the restore; only what is newer than the
   backup has to be bought, which costs money (ask the owner first):
   `swellchart-data cme backfill BTC@cme-continuous --start <day of the backup> --max-cost 1`,
   and the same for every other active product (`ES@cme-continuous`, `ETH@cme-continuous`). This is the
   only time a bought history is backfilled again; name the key and `--start` every time.

The restore script and the archive commands were tried locally. Nothing after them (deploy,
backfill, a worker on restored data) has been rehearsed.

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

The worker reads about 0.55 GB a day since #79 (issue #75 has the figures and how they were measured).

Near the size limit:

- 1m bars older than 90 days belong in the archive: `swellchart-archive status`, then `run`. The
  nightly run is at 03:30 UTC. After trimming, a partition that is busy for a second is compacted
  the next night, so the size can fall a day late.
- Shorten `data.one_minute_days_in_postgres` (Settings › Analysis), or upgrade the plan.

The archive has no second copy unless you make one.

## CPI and jobs dates

The worker reads them weekly. Only when a site refuses it, or the app says the calendar may be out of date and
`releases read` does not help, load them by hand: `swellchart-data releases load cpi <saved page>` and
`load jobs_report <saved page>` ([README](../README.md#market-context)).

## Tree News

Pushed headlines and posts (#140), an eighth news source: context, never a signal. Members see none of it until the news
list offers it, but for the headlines beside a sudden move and, for a member who switched them on, in messages.

- **Before switching on:** the owner has seen the account list (`backend/src/swellchart/news/tree/accounts.py`).
  `swellchart-data news tree-check --minutes 10` says what arrives: field names, counts, accounts, delays and pings, never
  a text, and writes nothing to the database. `--sample <file>` also keeps raw messages in a file; keep it out of the
  repository and delete it afterwards. From Railway's shell it uses the worker's key.
- **Switch on:** `TREE_NEWS_ENABLED=true` on the worker, and `TREE_NEWS_API_KEY` if there is one. Redeploy the worker.
  Its log says `tree: connected; login sent` and then `tree: login accepted`, or `tree: connected without a key`. A key
  the server does not accept shows as `tree: refused`. With a free key Tree sends articles 5 s late. The switch takes `true` or `false` (also `1`, `0`,
  `yes`, `no`, `on`, `off`); anything else is off, with one line in the log that says so.
- **Switch off:** remove `TREE_NEWS_ENABLED` (or set it `false`) and redeploy the worker. No thread and no connection
  start; what was stored stays.
- **State:** `swellchart-data news status`, the line `tree:`. `connected`; `connection lost` since it was last heard;
  `silent` when it has been connected for 3 h and nothing arrived in them; `not allowed` when the key or access is
  refused twice in a row (it tries again after 1 min, then waits 1 h, doubling to 24 h). A deployment can show one
  refusal while the old worker is still connected. `switched off` when the worker last started without the connection
  (written at the start; if that fails, as before the migration is applied, again every 10 minutes). Worker log lines start with `tree:`; an hour's counts name hosts of links of unknown kind and field names of
  messages that were not understood, never a text.
- **Kept:** what is shown stays. Held back items are deleted by the `tree_prune` job after 30 days, except those
  beside a price move (`price_move_headline`), which stay.
- **Delete everything of Tree:** switch off first, then `swellchart-data news tree-forget --yes`. It deletes every `tree`
  headline and the connection's state (not that it is switched off), for good, and blanks their text in stored alerts and alert events (messages
  already in Telegram chats stay). Do this before going back to a release older than the one that added the source.
- **Before going back to a release without the messages about sudden moves,** remove what it cannot read, in the SQL
  editor: `delete from alert where type = 'price_move';` (a waiting one would stop all delivery) and
  `update user_settings set data = data #- '{alerts,price_move}' #- '{alerts,news_tree}';` (a member who saved one of
  them would get default alert settings).
- **A deployment or restart** closes the connection and stores what waits before the worker stops. What Tree sends
  while no worker is connected is not received.
- **After a break,** a restart included, the worker asks Tree's list of recent items once and keeps what lies in the
  break, at most its last day, never as received live. Up to 300 items are asked for, about three days of them when this was measured.
  `CATCH_UP_PERMITTED` in `news/tree/intake.py` switches this off.
- **Noisy outlets:** the `tree_prune` job logs once a day how many articles came from each site.

## When something is wrong

The `swellchart-*` commands here work on production as [above](#commands-against-production).

| Symptom | How to see it | What to do |
| --- | --- | --- |
| **Feed stale** (banner in the app, alert to admins) | worker log: `Feed ... is stale`; `uv run swellchart-data status`; `select * from feed_status` | It recovers by itself and fills the last 72 h of holes. `swellchart-data check` shows whether the exchange answers from here. For an older hole: `swellchart-data repair <key> --start <date>`. A Binance HTTP 451: `BINANCE_API_URL`. |
| **Sealing key lost**, or a wrong one was on the worker | Bybit accounts show `stopped`, reason `sealing_key_changed`, or nothing opens them | `swellchart-admin bybit keygen`, then the new private key on the worker **first**, then the public key on the API, then every member connects their key again ([README](../README.md#bybit-account)). The stored keys cannot be recovered. |
| **Relay down**, or its server lost | `bybit status` says `relay_down`; the worker's log says why | [README](../README.md#a-relay-with-a-fixed-address), "When it stops working". Server lost: set up a new one there, new variables on the worker, the new address in `WORKER_OUTBOUND_IPS`, and every member binds their key to it at Bybit. |
| **Bybit `retCode 10006`** ("Too many visits") | worker log | The outgoing address is shared and someone else used up the limit. The poll is tried again within its minute and no bar is lost. Act only if it lasts for hours: redeploy the worker, which may get another address. |
| **Release calendar may be out of date** (a note on the Context card) | `swellchart-data releases status`; worker log: `release calendar` | `swellchart-data releases read`. A page that answers `refused`: save it in a browser and `swellchart-data releases load cpi <file>` or `load jobs_report <file>` ([README](../README.md#market-context)). `changed`: the page's layout moved; paste its table as text, or fix the reader. |
| **The long/short ratio is refused or stands still** (the Context card says so) | worker log: `long/short ratio`; `select * from market_metric_source` | `refused` (probably the server's region): Settings › Analysis › Market context, choose the other source; the history starts anew. `unreachable`: it is asked again each hour. `changed`: the answer has another shape; fix the reader in `market_context/sources.py`. The same for `implied volatility` (Deribit), which has no other source. |
| **Worker silent** | Healthchecks alert; no new log lines | Railway › the worker's deployments and logs; redeploy. Keep **one** replica. Holes of the last 72 h are filled on restart. |
| **Alerts do not arrive** | Settings › Telegram: the recent alerts and what happened to each | `dropped` or `suppressed` says why (quiet hours, a repeat, an outdated feed message). Not linked: link again. Nothing at all: `TELEGRAM_BOT_TOKEN` on the worker, its log, and no second worker on the same bot. |
| **A news source is refused or silent** | `uv run swellchart-data news status`; worker log: `news: <source> could not be read` | `news check <source>` from Railway's shell shows whether it answers there (the address differs from yours). `refused`: leave it; it is tried once an hour to once a day. No other User-Agent, mirror or scraping. `changed`: the feed moved or cannot be read; fix its address or remove its line in `news/sources.py`. |
| **A site asks for its headlines to be deleted** | | First remove the source's line in `news/sources.py` and deploy the worker: a headline still in a feed otherwise comes back as version 1, received now and live. Then delete with SQL: `delete from news_headline where source = '<source>'`. For single items, delete every version: `where source = '<source>' and item_key in (...)`. |
| **A member is locked out** | | Settings › Members › Reset sign-in; an admin: `swellchart-admin reset <user id>`. "No access": they are not a member, invite them. |
| **Copilot answers 503** | the copilot panel | `ANTHROPIC_API_KEY` is missing on the API. |
| **Copilot "used today's messages"** (429) | the panel's counter | Resets at 00:00 UTC. The cap is `copilot.max_messages_per_user_per_day` (Settings › Analysis). |
| **A backtest hangs** | Backtests screen or `GET /backtests/{id}`; `select id, status, heartbeat_at from backtest_run order by id desc limit 5` | A run with no heartbeat for 10 minutes is taken up again by the next service start (every 5 minutes), at most 3 times. To give up: `POST /backtests/{id}/cancel`. A year takes hours: check `heartbeat_at` before deciding it hangs. |
| **Database full / read-only** | writes fail: `cannot execute ... in a read-only transaction` | See [Limits](#limits). Upgrade the plan, or free space after `set default_transaction_read_only = off;` in your session. **[platform docs]** |
| **A release did not arrive** | `/health`, the deployment list | `railway redeploy --service <name> --commit <sha>`. |
