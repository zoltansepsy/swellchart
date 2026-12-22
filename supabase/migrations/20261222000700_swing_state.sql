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
  -- The candle data version (candle_version, summed over the series the level is built from) and
  -- the last processed bar as the level saw them. A different version, or a changed last bar,
  -- means bars the level used were revised or filled in: it is rebuilt.
  data_version bigint not null check (data_version >= 0),
  -- The same for the series the history before the instrument's own bars comes from (0: none).
  history_version bigint not null default 0 check (history_version >= 0),
  tail_o double precision not null,
  tail_h double precision not null,
  tail_l double precision not null,
  tail_c double precision not null,
  tail_spike boolean not null,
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

-- Which extreme of a bar came first, when the 1m bars inside it decided it. Kept after the 1m bars
-- are deleted (they stay in Postgres 90 days), so a later rebuild orders the bar the same way and
-- results as of an earlier time do not change. h and l are the bar's values when it was decided:
-- a revised bar is decided again.
create table bar_order (
  instrument_id bigint not null references instrument (id),
  tf text not null check (tf in ('15m', '1h', '4h', '1d', '1w')),
  ts_open timestamptz not null,
  h double precision not null,
  l double precision not null,
  first text not null check (first in ('HL', 'LH')),
  primary key (instrument_id, tf, ts_open)
);

alter table bar_order enable row level security;
revoke all on bar_order from anon, authenticated;
