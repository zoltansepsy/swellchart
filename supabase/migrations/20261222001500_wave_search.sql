-- Wave search (#20): snapshot ranks, one head row per scenario, the search state.
-- Spec: Elliott Wave engine › Search, Lifecycle; Core tables (scenario, scenario_event).

-- The rank of a snapshot among the stored counts of its timeframe (1 = best); null once the
-- scenario has left the stored set.
alter table scenario add column rank integer check (rank >= 1);

-- Scenario ids are <instrument slug>-<tf>-<six digits>; the number comes from here.
create sequence scenario_seq;
revoke all on sequence scenario_seq from anon, authenticated;

-- One row per scenario: its latest snapshot and whether it is in the current stored set.
-- Snapshots stay append-only; only this row moves.
create table scenario_head (
  id text primary key,
  instrument_id bigint not null references instrument (id),
  tf text not null check (tf in ('15m', '1h', '4h', '1d', '1w')),
  status text not null check (status in (
    'candidate', 'active', 'target_hit', 'invalidated', 'completed', 'superseded'
  )),
  rank integer check (rank >= 1),
  -- In the latest run's stored set: live, or completed and still found by the search.
  current boolean not null,
  first_as_of timestamptz not null,
  as_of timestamptz not null,
  -- When it left the stored set without ending (a count that returns keeps its id, within a
  -- window of bars from this time); null while it is in the set. An ended scenario keeps it.
  left_as_of timestamptz,
  -- Hash of the latest snapshot's content without as_of and the in-progress wave's end:
  -- a new snapshot is written only when it differs.
  fingerprint text not null,
  foreign key (id, as_of) references scenario (id, as_of),
  check (first_as_of <= as_of),
  check (not current or status not in ('invalidated', 'superseded')),
  check (not current or left_as_of is null)
);

create index scenario_head_current_idx on scenario_head (instrument_id, tf, rank) where current;
create index scenario_head_status_idx on scenario_head (instrument_id, tf, status, as_of desc);
-- The departed scenarios a search looks at (left the set, not ended).
create index scenario_head_departed_idx on scenario_head (instrument_id, tf, left_as_of)
  where not current and status not in ('invalidated', 'superseded');

alter table scenario_event
  add constraint scenario_event_scenario_fkey
    foreign key (scenario_id) references scenario_head (id);

-- The search's working state per instrument and timeframe (spec: Search, incremental).
create table wave_state (
  instrument_id bigint not null references instrument (id),
  tf text not null check (tf in ('15m', '1h', '4h', '1d', '1w')),
  -- The newest as_of the step ran for; an older one is skipped.
  as_of timestamptz not null,
  engine_version text not null,
  settings_hash text not null,
  -- UTC date of the last full restart from the anchors (restarted at most once a day).
  restarted_on date not null,
  timed_out boolean not null default false,
  -- {"last_pivot": {coarse|medium|fine: iso|null},
  --  "levels": {coarse|medium: {"anchors": [iso], "frontier": iso|null,
  --                             "history_hash": text, "beam": [entry]}}}
  search jsonb not null,
  updated_at timestamptz not null default now(),
  primary key (instrument_id, tf)
);

alter table scenario_head enable row level security;
alter table wave_state enable row level security;
revoke all on scenario_head, wave_state from anon, authenticated;
