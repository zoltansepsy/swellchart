-- Trend filter (#112): one row per completed daily candle, derived from the stored closes and
-- rebuilt by the worker. Shared by every member. RLS on, nothing granted to browser roles: the API
-- and the worker connect directly. `event` says when to ask the API again.

-- Mirrored in swellchart/domain.py (EventType). A shared event: it has no user.
alter table event drop constraint event_type_check;
alter table event add constraint event_type_check
  check (type in ('scenario', 'gap', 'plan', 'alert', 'health', 'backtest', 'account', 'road_map',
    'trend_filter'));

-- Mirrored in swellchart/domain.py (AlertType).
alter table alert drop constraint alert_type_known;
alter table alert add constraint alert_type_known check (type in (
  'new_plan', 'plan_entry_zone', 'scenario_invalidated', 'target_reached', 'gap_filled',
  'new_gap', 'gap_proximity', 'feed_stale', 'feed_recovered', 'test', 'daily_brief',
  'account_key', 'account_key_expiry', 'account_sync_failing', 'account_margin_mode',
  'position_no_stop', 'position_near_liquidation',
  'road_map_zone', 'road_map_stage_done', 'road_map_cancelled',
  'trend_filter'
));

-- NaN sorts above every number in Postgres, so the range checks refuse it too.
create table trend_filter_day (
  instrument_id bigint not null references instrument (id),
  day date not null,  -- the UTC day the candle opened; the row counts from day + 1, 00:00 UTC
  close double precision not null check (close > 0 and close < 'Infinity'),
  votes_up smallint not null check (votes_up between 0 and 4),
  score double precision not null check (score >= 0 and score <= 1),
  volatility double precision not null check (volatility >= 0 and volatility < 'Infinity'),
  wanted double precision not null check (wanted >= 0 and wanted <= 1),  -- before no-flicker
  size_limit double precision not null check (size_limit >= 0 and size_limit <= 1),  -- published
  primary key (instrument_id, day),
  constraint trend_filter_day_no_score_no_size check (score > 0 or wanted = 0),
  constraint trend_filter_day_flat_together check ((wanted = 0) = (size_limit = 0))
);

alter table trend_filter_day enable row level security;
revoke all on trend_filter_day from anon, authenticated;
