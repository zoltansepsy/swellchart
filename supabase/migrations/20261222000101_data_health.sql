-- Data health (spec: Data layer › Data quality). The worker writes these, the API reads them, and
-- browsers read neither: feed changes reach them as `health` rows in `event`.

-- A 1m bar missing on a liquid instrument during its trading hours that the one re-fetch did not
-- fill. One row per minute, so a bar that arrives later just deletes its row, and a minute with a
-- row is never re-fetched again.
create table candle_hole (
  instrument_id bigint not null references instrument (id),
  ts_open timestamptz not null,
  detected_at timestamptz not null default now(),
  primary key (instrument_id, ts_open),
  -- Whole minutes only (epoch arithmetic, so the session time zone does not matter).
  check (mod(extract(epoch from ts_open), 60) = 0)
);

-- The state of each live feed. Backfills do not touch it.
create table feed_status (
  instrument_id bigint primary key references instrument (id),
  -- How often the feed delivers bars: 1 minute for exchange feeds, 15 minutes for CME polling.
  cadence interval not null check (cadence > interval '0'),
  -- Close time (ts_open + bar length) of the newest bar received.
  last_bar_close timestamptz not null,
  last_received_at timestamptz not null,
  status text not null default 'live' check (status in ('live', 'stale')),
  status_since timestamptz not null default now()
);

alter table candle_hole enable row level security;
alter table feed_status enable row level security;
revoke all on candle_hole, feed_status from anon, authenticated;
