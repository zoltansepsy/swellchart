-- A counter per series that a writer bumps when a write changes bars behind the newest one:
-- inserts, revised values or deletes. Appends and rewrites of the newest bar (a forming bucket)
-- do not count. A reader that kept the counter of the data it analysed can tell by comparing it
-- whether anything it used was revised or filled in since (the swings step does).
create table candle_version (
  instrument_id bigint not null references instrument (id),
  tf text not null check (tf in ('1m', '15m', '1h', '4h', '1d', '1w')),
  version bigint not null default 0 check (version >= 0),
  primary key (instrument_id, tf)
);

alter table candle_version enable row level security;
revoke all on candle_version from anon, authenticated;
