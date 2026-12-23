-- Calibration and guideline weight tuning (#29). Spec: Backtesting, calibration and testing >
-- Calibration and weight tuning; Users and access (calibration is shared, admins apply it;
-- backtest runs, and what is fitted on them, are personal).
--
-- `calibration_fit` is a queue of fits on a finished run, worked off by the backtest service.
-- `calibration` is the shared history: one row per change, never updated; the newest is in force.
-- Access: RLS on, nothing granted to browser roles. Enumerations mirror swellchart.domain.

-- Whether the count could still reach its first target when it was first shown. Null: recorded
-- before this column existed.
alter table backtest_scenario add column open_target boolean;
-- For a count with an open target: what price decided first after it was shown (followed on after
-- it left the stored set), when, and whether it had left by then. Null: not such a count, or
-- recorded before these columns existed.
alter table backtest_scenario add column resolution text
  check (resolution in ('target', 'broken', 'unresolved'));
alter table backtest_scenario add column resolved_at timestamptz;
alter table backtest_scenario add column resolved_away boolean;
alter table backtest_scenario add constraint backtest_scenario_resolution check (
  num_nulls(resolved_at, resolved_away) = case
    when resolution in ('target', 'broken') then 0 else 2 end);

-- One row per year of a run whose scoring data is kept (a Parquet file in Storage).
create table backtest_features (
  run_id bigint not null,
  user_id uuid not null,
  year smallint not null,
  object_path text not null unique check (char_length(object_path) between 1 and 300),
  sha256 text not null check (sha256 ~ '^[0-9a-f]{64}$'),
  byte_size integer not null check (byte_size > 0),
  set_count integer not null check (set_count >= 0),
  row_count integer not null check (row_count >= set_count),
  created_at timestamptz not null default now(),
  primary key (run_id, year),
  foreign key (run_id, year) references backtest_chunk (run_id, year) on delete cascade,
  foreign key (run_id, user_id) references backtest_run (id, user_id) on delete cascade
);

create table calibration_fit (
  id bigint generated always as identity primary key,
  user_id uuid not null,
  run_id bigint not null,
  tune boolean not null,
  status text not null default 'queued'
    check (status in ('queued', 'running', 'succeeded', 'failed')),
  engine_version text not null,
  settings_hash text not null,
  -- Claims so far; the current one owns the fit while it is running.
  attempts integer not null default 0 check (attempts >= 0),
  report jsonb,
  error text check (error is null or char_length(error) <= 2000),
  created_at timestamptz not null default now(),
  started_at timestamptz,
  finished_at timestamptz,
  foreign key (run_id, user_id) references backtest_run (id, user_id) on delete cascade,
  constraint calibration_fit_running check (status <> 'running' or started_at is not null),
  constraint calibration_fit_succeeded check (
    status <> 'succeeded' or (report is not null and finished_at is not null)),
  constraint calibration_fit_failed check (
    status <> 'failed' or (error is not null and finished_at is not null))
);
create unique index calibration_fit_active_idx on calibration_fit (user_id)
  where status in ('queued', 'running');
create index calibration_fit_user_idx on calibration_fit (user_id, created_at desc);
create index calibration_fit_run_idx on calibration_fit (run_id, user_id);

create table calibration (
  id bigint generated always as identity primary key,
  kind text not null check (kind in ('applied', 'reverted')),
  applied_at timestamptz not null default now(),
  -- Who. The name stays when the member is removed.
  applied_by uuid references private.app_user (user_id) on delete set null,
  applied_by_name text check (applied_by_name is null or char_length(applied_by_name) <= 200),
  fit_id bigint references calibration_fit (id) on delete set null,
  -- A revert restores the state before this row.
  undoes_id bigint references calibration (id),
  -- The five are null together: no calibration in force.
  curves jsonb,
  method text check (method in ('replayed', 'rescored')),
  engine_version text,
  settings_hash text,
  fitted_on jsonb,
  -- waves.guideline_weights before and after the change.
  weights_before jsonb not null,
  weights_after jsonb not null,
  constraint calibration_whole check (
    num_nulls(curves, method, engine_version, settings_hash, fitted_on) in (0, 5)),
  constraint calibration_applied check (kind <> 'applied' or curves is not null),
  constraint calibration_reverted check ((kind = 'reverted') = (undoes_id is not null))
);
create index calibration_fit_ref_idx on calibration (fit_id);

alter table backtest_features enable row level security;
alter table calibration_fit enable row level security;
alter table calibration enable row level security;
revoke all on backtest_features, calibration_fit, calibration from anon, authenticated;

create policy "own rows" on backtest_features for select to authenticated
  using (user_id = (select auth.uid()) and (select auth.jwt() ->> 'aal') = 'aal2');
create policy "own rows" on calibration_fit for select to authenticated
  using (user_id = (select auth.uid()) and (select auth.jwt() ->> 'aal') = 'aal2');
