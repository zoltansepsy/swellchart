-- Backtests (#28). Spec: Backtesting, calibration and testing > Walk-forward replay, Metrics;
-- System architecture > Stack (a backtest service started on demand); API (/backtests); Users
-- and access (backtest runs are personal).
--
-- A run belongs to the user who started it. Its chunks, trades and scenario outcomes carry the
-- same user_id through composite foreign keys, so none can point at another user's run, and
-- removing the user removes them all. Access: RLS on, nothing granted to browser roles, "own
-- rows" policies as a second line of defence. The browser hears about a run only through its own
-- `backtest` events. Enumerations are text with check constraints, mirrored in swellchart.domain.

create table backtest_run (
  id bigint generated always as identity primary key,
  user_id uuid not null references private.app_user (user_id) on delete cascade,
  status text not null default 'queued'
    check (status in ('queued', 'running', 'succeeded', 'failed', 'cancelled')),
  instrument_id bigint not null references instrument (id),
  plan_instrument_id bigint not null references instrument (id),
  -- The range the run covers. What was asked for, why it differs and the estimated duration are
  -- in `request`.
  range_start date not null,
  range_end date not null,
  request jsonb not null default '{}',
  equity_usd double precision not null check (equity_usd > 0),
  -- The settings the run uses, taken when it was started (full models).
  analysis_settings jsonb not null,
  user_settings jsonb not null,
  engine_version text not null,
  chunks_total integer not null default 0 check (chunks_total >= 0),
  chunks_done integer not null default 0 check (chunks_done >= 0),
  -- Claims so far; the current one owns the run while it is running.
  attempts integer not null default 0 check (attempts >= 0),
  -- Claims in a row that finished no year: the run fails when there are too many.
  stalls integer not null default 0 check (stalls >= 0),
  -- Why the last attempt left the run for stale recovery, when it could say.
  last_interruption text check (
    last_interruption is null or char_length(last_interruption) <= 2000),
  last_interruption_attempt integer check (last_interruption_attempt >= 1),
  report jsonb,
  error text check (error is null or char_length(error) <= 2000),
  created_at timestamptz not null default now(),
  started_at timestamptz,
  heartbeat_at timestamptz,
  finished_at timestamptz,
  constraint backtest_run_id_user_key unique (id, user_id),
  constraint backtest_run_interruption check (
    (last_interruption is null) = (last_interruption_attempt is null)),
  constraint backtest_run_range check (range_end > range_start),
  constraint backtest_run_chunks check (chunks_done <= chunks_total),
  constraint backtest_run_running check (
    status <> 'running' or (started_at is not null and heartbeat_at is not null)),
  constraint backtest_run_succeeded check (
    status <> 'succeeded' or (report is not null and finished_at is not null)),
  constraint backtest_run_failed check (
    status <> 'failed' or (error is not null and finished_at is not null)),
  constraint backtest_run_cancelled check (status <> 'cancelled' or finished_at is not null)
);

-- At most one queued or running run per user; the service runs one at a time, oldest first.
create unique index backtest_run_active_idx on backtest_run (user_id)
  where status in ('queued', 'running');
create index backtest_run_user_idx on backtest_run (user_id, created_at desc);
create index backtest_run_queue_idx on backtest_run (created_at, id) where status = 'queued';

-- One row: what the backtest service last said about itself, for the API's duration estimate.
create table backtest_service (
  singleton boolean primary key default true check (singleton),
  workers integer not null check (workers >= 1),
  seen_at timestamptz not null
);
alter table backtest_service enable row level security;
revoke all on backtest_service from anon, authenticated;

create table backtest_chunk (
  run_id bigint not null,
  user_id uuid not null,
  year smallint not null check (year between 2000 and 2100),
  record_start timestamptz not null,
  record_end timestamptz not null,
  status text not null default 'pending'
    check (status in ('pending', 'running', 'succeeded', 'failed')),
  progress double precision not null default 0 check (progress >= 0 and progress <= 1),
  summary jsonb,
  engine_version text,               -- what replayed the year; set when it succeeds
  error text check (error is null or char_length(error) <= 2000),
  started_at timestamptz,
  finished_at timestamptz,
  updated_at timestamptz not null default now(),
  primary key (run_id, year),
  foreign key (run_id, user_id) references backtest_run (id, user_id) on delete cascade,
  constraint backtest_chunk_range check (record_end > record_start),
  constraint backtest_chunk_succeeded check (
    status <> 'succeeded' or (summary is not null and engine_version is not null
                              and progress = 1 and finished_at is not null))
);

create table backtest_trade (
  run_id bigint not null,
  user_id uuid not null,
  year smallint not null,
  plan_id integer not null,          -- the replay's plan id, unique within the chunk
  scenario_id text not null,         -- the replay's scenario id, unique within the chunk
  tf text not null check (tf in ('15m', '1h', '4h', '1d', '1w')),
  setup_type text not null check (setup_type in (
    'wave_3', 'wave_5', 'wave_c', 'end_of_correction', 'triangle_thrust')),
  side text not null check (side in ('long', 'short')),
  entry_kind text not null check (entry_kind in ('limit', 'stop')),
  counter_trend boolean not null,
  confidence double precision not null check (confidence >= 0 and confidence <= 1),
  scenario_rank integer check (scenario_rank is null or scenario_rank >= 1),
  -- Made before the perpetual's 1m history began: the wave series' 1m bars stood in.
  proxy boolean not null,
  made_at timestamptz not null,
  window_end timestamptz not null,
  entry double precision not null check (entry > 0),
  stop double precision not null check (stop > 0),
  target double precision not null check (target > 0),
  rr_planned double precision not null check (rr_planned > 0),
  qty double precision not null check (qty > 0),
  risk_usd double precision not null check (risk_usd >= 0),
  outcome text not null check (outcome in (
    'target', 'stop', 'open', 'expired', 'missed', 'unknown')),
  filled_at timestamptz,
  exit_at timestamptz,
  exit_price double precision check (exit_price is null or exit_price > 0),
  r double precision,
  funding_usd double precision,
  pnl_usd double precision,
  detail jsonb not null default '{}',
  primary key (run_id, year, plan_id),
  foreign key (run_id, year) references backtest_chunk (run_id, year) on delete cascade,
  foreign key (run_id, user_id) references backtest_run (id, user_id) on delete cascade,
  constraint backtest_trade_levels check (case side
    when 'long' then stop < entry and entry < target
    else target < entry and entry < stop end),
  constraint backtest_trade_window check (window_end >= made_at),
  constraint backtest_trade_filled check (
    (outcome in ('target', 'stop', 'open')) = (filled_at is not null)),
  -- A closed trade (target or stop) has its exit and result; any other has no exit at all.
  constraint backtest_trade_closed check (
    case when outcome in ('target', 'stop')
      then exit_at is not null and exit_price is not null and r is not null and pnl_usd is not null
      else exit_at is null and exit_price is null and r is null and pnl_usd is null
    end),
  constraint backtest_trade_times check (
    (filled_at is null or filled_at >= made_at) and (exit_at is null or exit_at >= filled_at))
);

create index backtest_trade_exit_idx on backtest_trade (run_id, exit_at);

create table backtest_scenario (
  run_id bigint not null,
  user_id uuid not null,
  year smallint not null,
  scenario_id text not null,
  tf text not null check (tf in ('15m', '1h', '4h', '1d', '1w')),
  degree text not null
    check (degree in ('Cycle', 'Primary', 'Intermediate', 'Minor', 'Minute', 'Minuette')),
  pattern text not null check (pattern in (
    'impulse', 'zigzag', 'flat', 'leading_diagonal', 'ending_diagonal',
    'contracting_triangle', 'combination')),
  direction text not null check (direction in ('up', 'down')),
  created_at timestamptz not null,
  shown_at timestamptz not null,
  confidence double precision not null check (confidence >= 0 and confidence <= 1),
  best_rank integer not null check (best_rank >= 1),
  target_hit_at timestamptz,
  invalidated_at timestamptz,
  completed_at timestamptz,
  ended text check (ended in ('invalidated', 'superseded', 'dropped')),
  ended_at timestamptz,
  open boolean not null,
  primary key (run_id, year, scenario_id),
  foreign key (run_id, year) references backtest_chunk (run_id, year) on delete cascade,
  foreign key (run_id, user_id) references backtest_run (id, user_id) on delete cascade,
  constraint backtest_scenario_shown check (shown_at >= created_at),
  constraint backtest_scenario_ended check ((ended is null) = (ended_at is null)),
  constraint backtest_scenario_open check (not open or ended is null)
);

-- Events: a run's progress goes to its user only (the existing "members read shared and own
-- events" policy does the filtering).
alter table event drop constraint event_type_check;
alter table event add constraint event_type_check
  check (type in ('scenario', 'gap', 'plan', 'alert', 'health', 'backtest'));
alter table event drop constraint event_personal_types_have_a_user;
alter table event add constraint event_personal_types_have_a_user
  check (type not in ('plan', 'alert', 'backtest') or user_id is not null);

-- Access ------------------------------------------------------------------------------------

alter table backtest_run enable row level security;
alter table backtest_chunk enable row level security;
alter table backtest_trade enable row level security;
alter table backtest_scenario enable row level security;
revoke all on backtest_run, backtest_chunk, backtest_trade, backtest_scenario
  from anon, authenticated;

create policy "own rows" on backtest_run for select to authenticated
  using (user_id = (select auth.uid()) and (select auth.jwt() ->> 'aal') = 'aal2');
create policy "own rows" on backtest_chunk for select to authenticated
  using (user_id = (select auth.uid()) and (select auth.jwt() ->> 'aal') = 'aal2');
create policy "own rows" on backtest_trade for select to authenticated
  using (user_id = (select auth.uid()) and (select auth.jwt() ->> 'aal') = 'aal2');
create policy "own rows" on backtest_scenario for select to authenticated
  using (user_id = (select auth.uid()) and (select auth.jwt() ->> 'aal') = 'aal2');
