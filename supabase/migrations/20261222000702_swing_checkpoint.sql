-- A full copy of a level's ZigZag state, saved at most once per UTC day per level (the state after
-- the last bar of a day) and kept 30 days. When bars behind the processed ones are revised, the
-- level resumes from the last checkpoint before the first changed bar instead of starting over
-- (spec: Swing detection › Incremental updates). Same columns as swing_state without the data
-- version and the tail bar: a checkpoint is valid while no bar up to processed_through changed,
-- and the step drops the ones a change reaches.
create table swing_checkpoint (
  instrument_id bigint not null references instrument (id),
  tf text not null check (tf in ('15m', '1h', '4h', '1d', '1w')),
  sensitivity text not null check (sensitivity in ('coarse', 'medium', 'fine')),
  -- ts_open of the last bar fed when the checkpoint was taken.
  processed_through timestamptz not null,
  first_bar timestamptz not null,
  trend text check (trend in ('up', 'down')),
  high_ts timestamptz,
  high_price double precision,
  high_threshold double precision,
  low_ts timestamptz,
  low_price double precision,
  low_threshold double precision,
  atr_value double precision,
  atr_seen integer not null default 0 check (atr_seen >= 0),
  atr_total double precision not null default 0,
  prev_close double precision,
  primary key (instrument_id, tf, sensitivity, processed_through),
  check (first_bar <= processed_through),
  check ((high_ts is null) = (high_price is null) and (high_ts is null) = (high_threshold is null)),
  check ((low_ts is null) = (low_price is null) and (low_ts is null) = (low_threshold is null)),
  check (trend is null
    or (trend = 'up' and high_ts is not null and low_ts is null)
    or (trend = 'down' and low_ts is not null and high_ts is null))
);

alter table swing_checkpoint enable row level security;
revoke all on swing_checkpoint from anon, authenticated;
