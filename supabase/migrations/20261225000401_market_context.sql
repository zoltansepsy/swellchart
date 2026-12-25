-- Market context (#113): hourly readings shown beside the analysis, never used by it. The worker writes them from
-- public sources, the API reads them; browsers do not.
-- Mirrored in swellchart/domain.py (ContextMetric, ContextSource, ContextSourceError).
create table market_metric (
  metric text not null
    constraint market_metric_known check (metric in ('long_short', 'implied_volatility')),
  source text not null
    constraint market_metric_source_known check (source in ('binance', 'bybit', 'deribit')),
  ts timestamptz not null check (isfinite(ts)),   -- the moment the value describes
  value double precision not null
    constraint market_metric_value_check check (value > 0 and value < 'Infinity'),  -- refuses NaN too
  fetched_at timestamptz not null,
  primary key (metric, source, ts),
  constraint market_metric_pair check ((metric = 'implied_volatility') = (source = 'deribit'))
);

-- One row per series, from its first try on.
create table market_metric_source (
  metric text not null
    constraint market_metric_state_known check (metric in ('long_short', 'implied_volatility')),
  source text not null
    constraint market_metric_state_source_known check (source in ('binance', 'bybit', 'deribit')),
  tried_at timestamptz not null,
  read_at timestamptz,                            -- the last time the source could be read
  error text                                      -- why the last try failed; null: it worked
    constraint market_metric_error_known check (error in ('refused', 'unreachable', 'changed')),
  primary key (metric, source),
  constraint market_metric_state_pair check ((metric = 'implied_volatility') = (source = 'deribit')),
  constraint market_metric_state_check check (read_at is not null or error is not null)
);

alter table market_metric enable row level security;
alter table market_metric_source enable row level security;
revoke all on market_metric, market_metric_source from anon, authenticated;
