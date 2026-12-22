-- A counter per series that a writer bumps when a write changes bars behind the newest one:
-- inserts, revised values or deletes. Appends and rewrites of the newest bar (a forming bucket)
-- do not count. A reader that kept the counter of the data it analysed can tell by comparing it
-- whether anything it used was revised or filled in since (the swings step does). Volume-only
-- writes do not count.
create table candle_version (
  instrument_id bigint not null references instrument (id),
  tf text not null check (tf in ('1m', '15m', '1h', '4h', '1d', '1w', '1d_session')),
  version bigint not null default 0 check (version >= 0),
  primary key (instrument_id, tf)
);

alter table candle_version enable row level security;
revoke all on candle_version from anon, authenticated;

-- Where each bump starts: the oldest bar the write changed. A reader that kept a version reads the
-- changes since it to learn how far back what it computed is invalid, and resumes from the last
-- checkpoint before that (the swings step does). The writer keeps 30 days of it; a reader whose
-- version is older than the log finds a gap and starts over.
create table candle_change (
  instrument_id bigint not null,
  tf text not null,
  version bigint not null check (version >= 1),
  first_ts timestamptz not null,
  created_at timestamptz not null default now(),
  primary key (instrument_id, tf, version),
  foreign key (instrument_id, tf) references candle_version (instrument_id, tf)
);

alter table candle_change enable row level security;
revoke all on candle_change from anon, authenticated;
