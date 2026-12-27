-- Total crypto market cap (#142): samples of one public source, kept beside the analysis and never
-- used by it. The worker writes them, the API reads them; browsers do not.
-- Mirrored in swellchart/domain.py (MarketCapSource, MarketCapError).
create table market_cap_sample (
  source text not null
    constraint market_cap_sample_source_known check (source in ('coinlore')),
  ts timestamptz not null check (isfinite(ts)),   -- when it was read
  total_usd double precision not null
    constraint market_cap_total_check check (total_usd > 0 and total_usd < 'Infinity'),  -- refuses NaN too
  btc_percent double precision not null
    constraint market_cap_btc_check check (btc_percent >= 0 and btc_percent <= 100),
  eth_percent double precision not null
    constraint market_cap_eth_check check (eth_percent >= 0 and eth_percent <= 100),
  primary key (source, ts)
);

-- One row per source, from its first try on.
create table market_cap_source (
  source text primary key
    constraint market_cap_source_known check (source in ('coinlore')),
  tried_at timestamptz not null,
  read_at timestamptz,                            -- the last time the source could be read
  error text                                      -- why the last try failed; null: it worked
    constraint market_cap_error_known
      check (error in ('refused', 'unreachable', 'changed', 'absurd')),
  seen_total double precision,                    -- the total of the last reading
  changed_at timestamptz,                         -- when that total was first read
  held jsonb not null default '[]'                -- a jump waiting to be confirmed
    constraint market_cap_held_list check (jsonb_typeof(held) = 'array'),
  constraint market_cap_state_check check (read_at is not null or error is not null)
);

alter table market_cap_sample enable row level security;
alter table market_cap_source enable row level security;
revoke all on market_cap_sample, market_cap_source from anon, authenticated;
