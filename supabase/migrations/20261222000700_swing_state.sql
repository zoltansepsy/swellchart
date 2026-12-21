-- The ZigZag state per instrument, timeframe and sensitivity: where the incremental tail update
-- resumes (spec: Swing detection › Incremental updates). Pivots themselves are in `pivot`.
create table swing_state (
  instrument_id bigint not null references instrument (id),
  tf text not null check (tf in ('15m', '1h', '4h', '1d', '1w')),
  sensitivity text not null check (sensitivity in ('coarse', 'medium', 'fine')),
  -- What the level's pivots were computed with. A change rebuilds the level.
  threshold text not null,
  scale text not null check (scale in ('log', 'linear')),
  atr_period integer not null check (atr_period >= 2),
  algorithm_version integer not null,
  -- ts_open of the first and the last bar fed to the ZigZag (spike bars included).
  first_bar timestamptz not null,
  processed_through timestamptz not null,
  -- up: tracking a provisional high; down: a provisional low; null: no pivot confirmed yet.
  trend text check (trend in ('up', 'down')),
  high_ts timestamptz,
  high_price double precision,
  high_threshold double precision,
  low_ts timestamptz,
  low_price double precision,
  low_threshold double precision,
  -- Wilder ATR state in the level's scale (ATR mode only).
  atr_value double precision,
  atr_seen integer not null default 0 check (atr_seen >= 0),
  atr_total double precision not null default 0,
  prev_close double precision,
  updated_at timestamptz not null default now(),
  primary key (instrument_id, tf, sensitivity),
  check (first_bar <= processed_through),
  check ((high_ts is null) = (high_price is null) and (high_ts is null) = (high_threshold is null)),
  check ((low_ts is null) = (low_price is null) and (low_ts is null) = (low_threshold is null)),
  check (trend is null
    or (trend = 'up' and high_ts is not null and low_ts is null)
    or (trend = 'down' and low_ts is not null and high_ts is null))
);

-- Float columns, not jsonb: the ATR and the thresholds come back bit-exact, so the incremental
-- update equals a full recomputation across a database round trip.
alter table swing_state enable row level security;
revoke all on swing_state from anon, authenticated;
