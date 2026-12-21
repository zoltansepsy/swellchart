-- Core schema (spec: Data layer, Core tables).
--
-- Access model: the API and worker connect to Postgres directly as the table owner and bypass
-- RLS. The browser only reads the `event` table, through Supabase Realtime, and only as the owner
-- with a TOTP-verified session. Every other table has RLS on and no policy, so the Data API
-- exposes nothing.
--
-- Enumerations are text columns with check constraints, so adding a value is a one-line
-- migration. Their values match swellchart.domain in the backend, plus the candle-only timeframe
-- 1d_session.

-- Extensions ----------------------------------------------------------------------------------

create schema if not exists partman;
create extension if not exists pg_partman with schema partman;
create extension if not exists pg_cron;

-- Owner ---------------------------------------------------------------------------------------

create schema if not exists private;

-- The single Supabase user allowed to use the app. Insert the owner's auth.users id once.
create table private.app_owner (
  user_id uuid primary key references auth.users (id) on delete cascade
);

create function private.is_owner() returns boolean
  language sql stable security definer set search_path = ''
as $$
  select exists (select 1 from private.app_owner where user_id = (select auth.uid()));
$$;

revoke all on function private.is_owner() from public;
grant usage on schema private to authenticated;
grant execute on function private.is_owner() to authenticated;

-- Instruments and sessions --------------------------------------------------------------------

-- A trading-hours profile, such as "cme-crypto" or "cme-equity-index".
create table session_profile (
  id text primary key,
  name text not null,
  notes text
);

-- Break windows, dated so a schedule change (such as CME crypto going 24/7 on 2026-05-29) is a
-- new row, not a code change. Times are local to `timezone`.
create table session_window (
  id bigint generated always as identity primary key,
  profile_id text not null references session_profile (id),
  valid_from date not null,
  valid_to date,
  kind text not null check (kind in ('weekend', 'daily_maint', 'sat_maint')),
  -- ISO weekday the break starts on, 1 = Monday ... 7 = Sunday.
  weekday smallint not null check (weekday between 1 and 7),
  start_time time not null,
  -- The break ends on `end_weekday` at `end_time` (a weekend break ends on another day).
  end_weekday smallint not null check (end_weekday between 1 and 7),
  end_time time not null,
  timezone text not null default 'America/Chicago',
  check (valid_to is null or valid_to > valid_from)
);

-- Dated exceptions from CME's holiday calendar.
create table session_holiday (
  id bigint generated always as identity primary key,
  profile_id text not null references session_profile (id),
  ts_close timestamptz not null,
  ts_reopen timestamptz not null,
  name text,
  check (ts_reopen > ts_close),
  unique (profile_id, ts_close)
);

create table instrument (
  id bigint generated always as identity primary key,
  symbol text not null,
  venue text not null,
  kind text not null check (kind in ('spot', 'perp', 'future', 'continuous')),
  -- The id used in the API and the scenario contract, for example BTCUSDT@binance-spot.
  key text generated always as (symbol || '@' || venue || '-' || kind) stored unique,
  tick_size double precision not null check (tick_size > 0),
  multiplier double precision not null default 1 check (multiplier > 0),
  session_profile_id text references session_profile (id),
  watched boolean not null default true,
  created_at timestamptz not null default now(),
  unique (symbol, venue, kind)
);

-- Front-month changes of a continuous series. Gaps and fills are never measured across a roll.
create table contract_roll (
  continuous_id bigint not null references instrument (id),
  ts timestamptz not null,
  from_contract text not null,
  to_contract text not null,
  last_price_from double precision not null,
  first_price_to double precision not null,
  primary key (continuous_id, ts)
);

-- Candles -------------------------------------------------------------------------------------

-- 1m is the base series; higher timeframes are resampled from it. 1d_session holds CME
-- session-aligned daily bars for gap work. Only the last 90 days of 1m stay here; older 1m
-- history lives as monthly Parquet files in the candles-archive storage bucket.
create table candle (
  instrument_id bigint not null references instrument (id),
  tf text not null check (tf in ('1m', '15m', '1h', '4h', '1d', '1w', '1d_session')),
  ts_open timestamptz not null,
  o double precision not null,
  h double precision not null,
  l double precision not null,
  c double precision not null,
  v double precision not null default 0,
  -- The contract a continuous-series bar came from.
  contract_symbol text,
  -- Spike bars are kept but never create gaps, pivots or fills (spec: Data quality).
  is_spike boolean not null default false,
  primary key (instrument_id, tf, ts_open),
  check (h >= l and o between l and h and c between l and h and l > 0)
) partition by range (ts_open);

-- Monthly partitions from Bitstamp's daily history (2011) onward, kept ahead by pg_partman.
select partman.create_parent(
  p_parent_table := 'public.candle',
  p_control := 'ts_open',
  p_interval := '1 month',
  p_premake := 3,
  p_start_partition := '2011-08-01'
);

select cron.schedule('partman-maintenance', '17 * * * *', 'call partman.run_maintenance_proc()');

-- CME session breaks found in the data, with the prices on each side.
create table session_break (
  id bigint generated always as identity primary key,
  instrument_id bigint not null references instrument (id),
  contract_symbol text not null,
  ts_close timestamptz not null,
  ts_reopen timestamptz not null,
  kind text not null
    check (kind in ('weekend', 'daily_maint', 'sat_maint', 'holiday', 'unscheduled')),
  last_price_before double precision,
  first_price_after double precision,
  unique (instrument_id, contract_symbol, ts_close)
);

-- Gaps ----------------------------------------------------------------------------------------

create table gap (
  id bigint generated always as identity primary key,
  instrument_id bigint not null references instrument (id),
  kind text not null check (kind in ('cme_session', 'maintenance', 'fvg')),
  tier text not null check (tier in ('primary', 'minor')),
  -- The FVG's timeframe; null for session gaps, which are measured on 1m data.
  tf text check (tf in ('15m', '1h', '4h', '1d', '1w')),
  formed_at timestamptz not null,
  -- Seed rows carry only a fill target, so direction and zone may be null for them.
  direction text check (direction in ('up', 'down')),
  zone_low double precision,
  zone_high double precision,
  fill_target double precision not null,
  contract_symbol text,
  session_break_id bigint references session_break (id),
  basis_at_formation double precision,
  status text not null default 'open' check (status in ('open', 'partial', 'filled')),
  fill_pct double precision not null default 0 check (fill_pct between 0 and 1),
  filled_at timestamptz,
  -- Furthest price travelled away from the zone before the fill.
  max_excursion double precision,
  -- FVGs older than their timeframe's bar limit are hidden, never deleted.
  hidden boolean not null default false,
  source text not null default 'computed' check (source in ('computed', 'seed')),
  notes text,
  created_at timestamptz not null default now(),
  check (source = 'seed' or (direction is not null and zone_low is not null and zone_high is not null)),
  check (zone_low is null or zone_high is null or zone_low <= zone_high),
  check ((status = 'filled') = (filled_at is not null) or source = 'seed')
);

create index gap_open_idx on gap (instrument_id, status) where status <> 'filled';
create index gap_formed_idx on gap (instrument_id, kind, formed_at desc);

-- Swings --------------------------------------------------------------------------------------

-- ZigZag pivots per sensitivity level. An analysis as of time T may only use pivots with
-- confirmed_at <= T. The last, unconfirmed extreme has confirmed_at null and is provisional.
create table pivot (
  instrument_id bigint not null references instrument (id),
  tf text not null check (tf in ('15m', '1h', '4h', '1d', '1w')),
  sensitivity text not null check (sensitivity in ('coarse', 'medium', 'fine')),
  -- The threshold the pivot was found with, for example "6atr" or "20%".
  threshold text not null,
  ts timestamptz not null,
  price double precision not null,
  kind text not null check (kind in ('H', 'L')),
  confirmed_at timestamptz,
  primary key (instrument_id, tf, sensitivity, ts),
  check (confirmed_at is null or confirmed_at >= ts)
);

create index pivot_confirmed_idx on pivot (instrument_id, tf, sensitivity, confirmed_at);

-- Scenarios -----------------------------------------------------------------------------------

-- Append-only snapshots: never update one in place, write a new row with a later as_of.
create table scenario (
  id text not null,
  as_of timestamptz not null,
  instrument_id bigint not null references instrument (id),
  tf text not null check (tf in ('15m', '1h', '4h', '1d', '1w')),
  degree text not null
    check (degree in ('Cycle', 'Primary', 'Intermediate', 'Minor', 'Minute', 'Minuette')),
  pattern text not null check (pattern in (
    'impulse', 'zigzag', 'flat', 'leading_diagonal', 'ending_diagonal',
    'contracting_triangle', 'combination'
  )),
  direction text not null check (direction in ('up', 'down')),
  position text not null,
  labels jsonb not null,
  status text not null check (status in (
    'candidate', 'active', 'target_hit', 'invalidated', 'completed', 'superseded'
  )),
  score double precision not null,
  relative_confidence double precision not null check (relative_confidence between 0 and 1),
  score_breakdown jsonb not null default '{}',
  invalidation jsonb not null,
  targets jsonb not null default '[]',
  parent_id text,
  engine_version text not null,
  settings_hash text not null,
  primary key (id, as_of)
);

create index scenario_lookup_idx on scenario (instrument_id, tf, as_of desc);

-- The latest snapshot of each scenario.
create view scenario_latest with (security_invoker = true) as
  select distinct on (id) * from scenario order by id, as_of desc;

create table scenario_event (
  id bigint generated always as identity primary key,
  scenario_id text not null,
  ts timestamptz not null,
  type text not null check (type in (
    'created', 'rescored', 'target_hit', 'invalidated', 'completed', 'superseded'
  )),
  payload jsonb not null default '{}'
);

create index scenario_event_idx on scenario_event (scenario_id, ts);

-- Plans and journal ---------------------------------------------------------------------------

create table trade_plan (
  id bigint generated always as identity primary key,
  scenario_id text not null,
  scenario_as_of timestamptz not null,
  instrument_id bigint not null references instrument (id),
  side text not null check (side in ('long', 'short')),
  setup_type text not null check (setup_type in (
    'wave_3', 'wave_5', 'wave_c', 'end_of_correction', 'triangle_thrust'
  )),
  counter_trend boolean not null default false,
  entry jsonb not null,
  stop double precision not null,
  targets jsonb not null,
  rr_tp1 double precision not null,
  qty double precision not null check (qty > 0),
  leverage double precision not null check (leverage >= 1),
  liq_price double precision,
  risk_usd double precision not null check (risk_usd >= 0),
  funding_estimate_usd double precision,
  warnings jsonb not null default '[]',
  status text not null default 'proposed'
    check (status in ('proposed', 'armed', 'taken', 'dismissed', 'expired', 'closed')),
  expires_at timestamptz,
  created_at timestamptz not null default now(),
  foreign key (scenario_id, scenario_as_of) references scenario (id, as_of)
);

create index trade_plan_status_idx on trade_plan (status, created_at desc);

create table journal (
  id bigint generated always as identity primary key,
  trade_plan_id bigint not null references trade_plan (id),
  taken boolean not null,
  fill_price double precision,
  exit_price double precision,
  notes text,
  created_at timestamptz not null default now()
);

-- Alerts, settings and events -----------------------------------------------------------------

create table alert (
  id bigint generated always as identity primary key,
  type text not null,
  ref_id text,
  channel text not null default 'telegram',
  -- Identical alerts within the dedupe window share a key and are sent once.
  dedupe_key text not null,
  sent_at timestamptz not null default now(),
  payload jsonb not null default '{}'
);

create index alert_dedupe_idx on alert (dedupe_key, sent_at desc);

-- One row of owner overrides; defaults live in swellchart.settings.
create table settings (
  id smallint primary key default 1 check (id = 1),
  data jsonb not null default '{}',
  updated_at timestamptz not null default now()
);

insert into settings (id) values (1);

-- Everything the web app should hear about live, pushed through Supabase Realtime.
create table event (
  id bigint generated always as identity primary key,
  ts timestamptz not null default now(),
  type text not null check (type in ('scenario', 'gap', 'plan', 'alert', 'health')),
  ref_id text,
  payload jsonb not null default '{}'
);

create index event_ts_idx on event (ts desc);

-- Access --------------------------------------------------------------------------------------

do $$
declare
  t record;
begin
  for t in
    select c.oid::regclass as rel
    from pg_class c
    join pg_namespace n on n.oid = c.relnamespace
    where n.nspname in ('public', 'private')
      and c.relkind in ('r', 'p')
      and not c.relispartition
  loop
    execute format('alter table %s enable row level security', t.rel);
  end loop;
end
$$;

revoke all on all tables in schema public from anon, authenticated;
revoke all on all sequences in schema public from anon, authenticated;
revoke all on all tables in schema private from anon, authenticated;
alter default privileges in schema public revoke all on tables from anon, authenticated;
alter default privileges in schema public revoke all on sequences from anon, authenticated;
alter default privileges in schema public revoke all on functions from anon, authenticated;
-- Postgres grants EXECUTE on new functions to PUBLIC; take that away too, so a future function is
-- never callable through the Data API by accident.
alter default privileges in schema public revoke execute on functions from public;

grant select on event to authenticated;

-- Owner only, and only after TOTP: the same rule the API enforces (aal2).
create policy "owner reads events" on event
  for select to authenticated
  using ((select private.is_owner()) and (select auth.jwt() ->> 'aal') = 'aal2');

alter publication supabase_realtime add table event;
