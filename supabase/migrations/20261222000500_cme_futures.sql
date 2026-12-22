-- CME futures through Databento (spec: Data layer › Sources, CME rows; Domain facts 3 and 4).
-- The worker and `swellchart-data cme` write these; browsers read none of them. contract_roll
-- (core schema) gets its rows from the same code.

-- Every futures contract seen in Databento's data. Each is also an instrument (kind 'future',
-- key like BTCZ2026@cme-future, not watched) that holds the contract's own 1m series.
create table futures_contract (
  instrument_id bigint primary key references instrument (id),
  -- The continuous series the contract belongs to (BTC@cme-continuous).
  continuous_id bigint not null references instrument (id),
  -- Root, month code and four-digit year (BTCZ2026): the contract_symbol on candles.
  contract_symbol text not null,
  -- CME's own symbol (BTCZ6). Its one-digit year repeats every ten years.
  raw_symbol text not null,
  -- Databento's instrument_id (CME's security id). CME may reuse it after expiry.
  databento_id bigint not null check (databento_id > 0),
  -- From the instrument definition; null when only the symbol was known.
  expiration timestamptz,
  created_at timestamptz not null default now(),
  unique (continuous_id, contract_symbol)
);

create index futures_contract_databento_idx on futures_contract (databento_id);

-- Minutes missing from a continuous series that another product filled: MBT's front month
-- filling BTC's. Fill-in minutes never set a price on either side of a session break (#15).
create table candle_fill (
  instrument_id bigint not null references instrument (id),
  ts_open timestamptz not null,
  source_instrument_id bigint not null references instrument (id),
  source_contract text not null,
  created_at timestamptz not null default now(),
  primary key (instrument_id, ts_open),
  check (mod(extract(epoch from ts_open)::bigint, 60) = 0)
);

-- Every Databento data request, with the cost estimate (metadata.get_cost) taken before it,
-- and the free whole-range estimates a backfill makes before it starts. Budgets add up
-- estimated_usd over pending, fetched and failed rows.
create table databento_cost (
  id bigint generated always as identity primary key,
  requested_at timestamptz not null,
  purpose text not null check (purpose in ('backfill', 'live', 'check')),
  outcome text not null
    check (outcome in ('estimated', 'refused', 'pending', 'fetched', 'failed')),
  dataset text not null,
  data_schema text not null check (data_schema in ('ohlcv-1m', 'definition')),
  stype_in text not null check (stype_in in ('continuous', 'instrument_id')),
  symbols text[] not null check (cardinality(symbols) > 0),
  start_at timestamptz not null,
  end_at timestamptz not null,
  estimated_usd double precision not null check (estimated_usd >= 0 and estimated_usd < 1e9),
  -- The budget the request was checked against.
  budget_usd double precision check (budget_usd >= 0),
  -- Records received, once fetched.
  records integer check (records >= 0),
  finished_at timestamptz,
  check (end_at > start_at)
);

create index databento_cost_spend_idx on databento_cost (purpose, requested_at);

alter table futures_contract enable row level security;
alter table candle_fill enable row level security;
alter table databento_cost enable row level security;
revoke all on futures_contract, candle_fill, databento_cost from anon, authenticated;
