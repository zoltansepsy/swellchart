-- Gap fill tracking and fair value gaps (#16; spec: Gap module › Fill tracking, Fair value gaps).

-- An FVG has the timeframe it was found on; a session gap has none (measured on 1m data). Every
-- existing row is a session gap with tf null.
alter table gap add constraint gap_tf_only_for_fvg check ((kind = 'fvg') = (tf is not null));

-- One FVG per candle (a candle cannot close a bullish and a bearish FVG).
create unique index gap_fvg_idx on gap (instrument_id, tf, formed_at) where kind = 'fvg';

-- The fill tracker's checkpoint per gap: its state after every non-spike 1m bar from the scan start
-- (session gaps: the first bar after the break; FVGs: formed_at) up to checkpoint_at (exclusive).
-- Live runs resume here and rescan at least the last 7 days. The gap's identity is copied: a gap whose
-- identity changed is tracked again from the start. Deleting a gap deletes its state.
create table gap_fill (
  gap_id bigint primary key references gap (id) on delete cascade,
  formed_at timestamptz not null,
  direction text not null check (direction in ('up', 'down')),
  zone_low double precision not null,
  zone_high double precision not null,
  fill_target double precision not null,
  contract_symbol text,
  checkpoint_at timestamptz not null,
  -- The current contract segment and the range it traded since the scan start or its roll.
  seg_contract text,
  seg_low double precision not null,
  seg_high double precision not null,
  -- Up gap: lowest low on the gap side, highest high; down gap: the reverse.
  deepest double precision not null,
  farthest double precision not null,
  -- Set when the gap filled before checkpoint_at: the state is final.
  filled_at timestamptz,
  check (zone_low < zone_high),
  check (fill_target = zone_low or fill_target = zone_high),
  check (seg_low <= seg_high),
  check (checkpoint_at >= formed_at - interval '1 minute'),
  check (filled_at is null or filled_at <= checkpoint_at)
);

-- The 1m data an instrument's fill state is as of (exclusive). #17 counts open gaps as not filled
-- up to here.
create table gap_fill_watermark (
  instrument_id bigint primary key references instrument (id),
  tracked_until timestamptz not null,
  updated_at timestamptz not null default now()
);

alter table gap_fill enable row level security;
alter table gap_fill_watermark enable row level security;
revoke all on gap_fill, gap_fill_watermark from anon, authenticated;
