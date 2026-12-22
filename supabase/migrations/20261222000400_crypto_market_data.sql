-- Crypto market data beyond candles (spec: Data layer › Sources; Trade planner › Size, leverage
-- and liquidation). The worker writes these from the exchanges' public endpoints; the API reads
-- the risk tiers and the current funding rate for sizing. Browsers read none of them.

-- Funding settlements of a perpetual, one row each.
create table funding_rate (
  instrument_id bigint not null references instrument (id),
  ts timestamptz not null,                       -- settlement time
  rate double precision not null check (rate > -1 and rate < 1),  -- per interval; > 0: longs pay
  primary key (instrument_id, ts)
);

-- The latest mark price, index price and current funding of each perpetual, refreshed every
-- minute. Only the latest is kept.
create table perp_quote (
  instrument_id bigint primary key references instrument (id),
  ts timestamptz not null,                       -- the exchange's snapshot time (else fetch time)
  mark_price double precision not null check (mark_price > 0),
  index_price double precision check (index_price > 0),
  funding_rate double precision not null check (funding_rate > -1 and funding_rate < 1),
  next_funding_at timestamptz,
  funding_interval_hours double precision check (funding_interval_hours > 0),
  fetched_at timestamptz not null
);

-- The exchange's risk-limit (maintenance margin) tiers, replaced as a whole when they change.
-- Cross-tier rules (limits rise, rates never fall) are checked in Python before storing.
create table risk_tier (
  instrument_id bigint not null references instrument (id),
  tier_id integer not null check (tier_id > 0),
  risk_limit_value double precision not null check (risk_limit_value > 0),
  maintenance_margin_rate double precision not null
    check (maintenance_margin_rate > 0 and maintenance_margin_rate < 1),
  initial_margin_rate double precision not null check (initial_margin_rate <= 1),
  max_leverage double precision not null check (max_leverage >= 1),
  mm_deduction double precision not null default 0 check (mm_deduction >= 0),
  fetched_at timestamptz not null,
  primary key (instrument_id, tier_id),
  check (initial_margin_rate > maintenance_margin_rate)
);

-- How far a backfill got: every bar in [start_at, done_until) of this series was fetched,
-- stored and resampled. An interrupted backfill resumes at done_until.
create table backfill_progress (
  instrument_id bigint not null references instrument (id),
  tf text not null check (tf in ('1m', '15m', '1h', '4h', '1d', '1w', '1d_session')),
  start_at timestamptz not null,
  done_until timestamptz not null,
  updated_at timestamptz not null default now(),
  primary key (instrument_id, tf),
  check (done_until >= start_at)
);

alter table funding_rate enable row level security;
alter table perp_quote enable row level security;
alter table risk_tier enable row level security;
alter table backfill_progress enable row level security;
revoke all on funding_rate, perp_quote, risk_tier, backfill_progress from anon, authenticated;
