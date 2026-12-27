-- Sudden price moves and the headlines published around them (#140). Shared market data, the same
-- for every member, written by the worker only and kept for good.
create table price_move (
  id bigint generated always as identity primary key,
  instrument_id bigint not null references instrument (id),
  direction text not null check (direction in ('up', 'down')),
  window_minutes integer not null check (window_minutes > 0),
  -- The open of the minute with the price the move is measured from, and the close of the last.
  started_at timestamptz not null,
  ended_at timestamptz not null,
  from_price double precision not null check (from_price > 0),
  to_price double precision not null check (to_price > 0),
  -- Fractions: 0.015 is 1.5%. `usual` is the usual size for that window and hour, `threshold`
  -- the size the move had to reach.
  size double precision not null check (size > 0),
  usual double precision not null check (usual >= 0),
  threshold double precision not null check (threshold > 0),
  detected_at timestamptz not null,
  -- False: Tree News was not connected, so a headline may be missing. Null: never connected.
  tree_connected boolean,
  unique (instrument_id, ended_at)
);
create index price_move_detected_idx on price_move (detected_at);

create table price_move_headline (
  move_id bigint not null references price_move (id) on delete cascade,
  -- The first version of the item. Deleting the item (`news tree-forget`) removes it here too.
  headline_id bigint not null references news_headline (id) on delete cascade,
  at_detection boolean not null,
  primary key (move_id, headline_id)
);
create index price_move_headline_headline_idx on price_move_headline (headline_id);

alter table price_move enable row level security;
alter table price_move_headline enable row level security;
revoke all on price_move, price_move_headline from anon, authenticated;
