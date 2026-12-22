-- Swing state (run with `supabase test db`).
begin;
create extension if not exists pgtap with schema extensions;
select plan(28);

select ok(
  (select relrowsecurity from pg_class where oid = 'public.swing_state'::regclass),
  'row level security is on for swing_state'
);

select is_empty(
  $$select 1 from information_schema.role_table_grants
    where table_schema = 'public' and table_name in ('swing_state', 'pivot')
      and grantee in ('anon', 'authenticated')$$,
  'browsers have no grants on the swing tables'
);

select lives_ok(
  $$insert into swing_state (instrument_id, tf, sensitivity, threshold, scale, atr_period,
      algorithm_version, data_version, tail_o, tail_h, tail_l, tail_c, tail_spike, first_bar, processed_through, trend, high_ts, high_price, high_threshold)
    select id, '1h', 'medium', '4atr', 'linear', 14, 1, 0, 1, 2, 0.5, 1.5, false, '2026-12-21 10:00+00',
      '2026-12-21 20:00+00', 'up', '2026-12-21 18:00+00', 110, 4
    from instrument where key = 'BTCUSDT@binance-spot'$$,
  'a valid swing state inserts'
);

select throws_ok(
  $$insert into swing_state (instrument_id, tf, sensitivity, threshold, scale, atr_period,
      algorithm_version, data_version, tail_o, tail_h, tail_l, tail_c, tail_spike, first_bar, processed_through, trend, high_ts, high_price, high_threshold,
      low_ts, low_price, low_threshold)
    select id, '1h', 'fine', '4atr', 'linear', 14, 1, 0, 1, 2, 0.5, 1.5, false, '2026-12-21 10:00+00',
      '2026-12-21 20:00+00', 'up', '2026-12-21 18:00+00', 110, 4,
      '2026-12-21 17:00+00', 100, 4
    from instrument where key = 'BTCUSDT@binance-spot'$$,
  '23514', null, 'an up trend has no low'
);

select throws_ok(
  $$insert into swing_state (instrument_id, tf, sensitivity, threshold, scale, atr_period,
      algorithm_version, data_version, tail_o, tail_h, tail_l, tail_c, tail_spike, first_bar, processed_through, trend)
    select id, '1h', 'fine', '4atr', 'linear', 14, 1, 0, 1, 2, 0.5, 1.5, false, '2026-12-21 10:00+00',
      '2026-12-21 20:00+00', 'down'
    from instrument where key = 'BTCUSDT@binance-spot'$$,
  '23514', null, 'a down trend has a low'
);

select throws_ok(
  $$insert into swing_state (instrument_id, tf, sensitivity, threshold, scale, atr_period,
      algorithm_version, data_version, tail_o, tail_h, tail_l, tail_c, tail_spike, first_bar, processed_through)
    select id, '1h', 'fine', '4atr', 'ln', 14, 1, 0, 1, 2, 0.5, 1.5, false, '2026-12-21 10:00+00', '2026-12-21 20:00+00'
    from instrument where key = 'BTCUSDT@binance-spot'$$,
  '23514', null, 'the scale is log or linear'
);

select throws_ok(
  $$insert into swing_state (instrument_id, tf, sensitivity, threshold, scale, atr_period,
      algorithm_version, data_version, tail_o, tail_h, tail_l, tail_c, tail_spike, first_bar, processed_through)
    select id, '1h', 'fine', '4atr', 'linear', 14, 1, 0, 1, 2, 0.5, 1.5, false, '2026-12-22 10:00+00', '2026-12-21 20:00+00'
    from instrument where key = 'BTCUSDT@binance-spot'$$,
  '23514', null, 'the first bar is not after the last'
);

select throws_ok(
  $$insert into swing_state (instrument_id, tf, sensitivity, threshold, scale, atr_period,
      algorithm_version, data_version, tail_o, tail_h, tail_l, tail_c, tail_spike, first_bar, processed_through, high_ts, high_price)
    select id, '1h', 'fine', '4atr', 'linear', 14, 1, 0, 1, 2, 0.5, 1.5, false, '2026-12-21 10:00+00',
      '2026-12-21 20:00+00', '2026-12-21 18:00+00', 110
    from instrument where key = 'BTCUSDT@binance-spot'$$,
  '23514', null, 'an extreme needs its threshold'
);

select throws_ok(
  $$insert into swing_state (instrument_id, tf, sensitivity, threshold, scale, atr_period,
      algorithm_version, data_version, tail_o, tail_h, tail_l, tail_c, tail_spike, first_bar, processed_through)
    select id, '1h', 'fine', '4atr', 'linear', 1, 1, 0, 1, 2, 0.5, 1.5, false, '2026-12-21 10:00+00', '2026-12-21 20:00+00'
    from instrument where key = 'BTCUSDT@binance-spot'$$,
  '23514', null, 'the ATR period is at least 2'
);

select lives_ok(
  $$insert into bar_order (instrument_id, tf, ts_open, h, l, first)
    select id, '1h', '2026-12-21 13:00+00', 112, 98, 'HL'
    from instrument where key = 'BTCUSDT@binance-spot'$$,
  'a decided bar order inserts'
);

select throws_ok(
  $$insert into bar_order (instrument_id, tf, ts_open, h, l, first)
    select id, '1h', '2026-12-21 14:00+00', 112, 98, 'up'
    from instrument where key = 'BTCUSDT@binance-spot'$$,
  '23514', null, 'the first extreme is HL or LH'
);

select throws_ok(
  $$insert into bar_order (instrument_id, tf, ts_open, h, l, first)
    select id, '1m', '2026-12-21 14:00+00', 112, 98, 'HL'
    from instrument where key = 'BTCUSDT@binance-spot'$$,
  '23514', null, 'bar orders are for 15m and above'
);

select lives_ok(
  $$insert into candle_version (instrument_id, tf, version)
    select id, '1m', 3 from instrument where key = 'BTCUSDT@binance-spot'$$,
  'a candle version inserts'
);

select throws_ok(
  $$insert into candle_version (instrument_id, tf, version)
    select id, '1m', -1 from instrument where key = 'BTCUSDT@bybit-perp'$$,
  '23514', null, 'a candle version is not negative'
);

select throws_ok(
  $$insert into candle_version (instrument_id, tf, version)
    select id, '2h', 1 from instrument where key = 'BTCUSDT@bybit-perp'$$,
  '23514', null, 'a candle version is for a known timeframe'
);

select ok(
  (select bool_and(relrowsecurity) from pg_class
    where oid in ('public.bar_order'::regclass, 'public.candle_version'::regclass,
      'public.candle_change'::regclass, 'public.swing_checkpoint'::regclass)),
  'row level security is on for bar_order, candle_version, candle_change and swing_checkpoint'
);

select is_empty(
  $$select 1 from information_schema.role_table_grants
    where table_schema = 'public' and table_name in ('bar_order', 'candle_version', 'candle_change', 'swing_checkpoint')
      and grantee in ('anon', 'authenticated')$$,
  'browsers have no grants on bar_order, candle_version, candle_change and swing_checkpoint'
);

select lives_ok(
  $$insert into candle_version (instrument_id, tf, version)
    select id, '1d_session', 1 from instrument where key = 'BTCUSDT@binance-spot'$$,
  'a candle version accepts the 1d_session timeframe, like candle'
);

select lives_ok(
  $$insert into candle_change (instrument_id, tf, version, first_ts)
    select id, '1m', 3, '2026-12-21 10:00+00' from instrument where key = 'BTCUSDT@binance-spot'$$,
  'a candle change inserts'
);

select throws_ok(
  $$insert into candle_change (instrument_id, tf, version, first_ts)
    select id, '1m', 0, '2026-12-21 10:00+00' from instrument where key = 'BTCUSDT@binance-spot'$$,
  '23514', null, 'a change belongs to a bump, so its version is at least 1'
);

select throws_ok(
  $$insert into candle_change (instrument_id, tf, version, first_ts)
    select id, '1h', 1, '2026-12-21 10:00+00' from instrument where key = 'BTCUSDT@binance-spot'$$,
  '23503', null, 'a change needs the series version it belongs to'
);

select lives_ok(
  $$insert into swing_checkpoint (instrument_id, tf, sensitivity, processed_through, first_bar, trend, high_ts, high_price, high_threshold)
    select id, '1h', 'medium', '2026-12-20 23:00+00', '2026-12-01 00:00+00', 'up', '2026-12-20 18:00+00', 110, 4
    from instrument where key = 'BTCUSDT@binance-spot'$$,
  'a valid swing checkpoint inserts'
);

select throws_ok(
  $$insert into swing_checkpoint (instrument_id, tf, sensitivity, processed_through, first_bar, trend)
    select id, '1h', 'medium', '2026-12-19 23:00+00', '2026-12-01 00:00+00', 'down'
    from instrument where key = 'BTCUSDT@binance-spot'$$,
  '23514', null, 'a checkpoint with a down trend has a low'
);

select throws_ok(
  $$insert into swing_checkpoint (instrument_id, tf, sensitivity, processed_through, first_bar)
    select id, '1h', 'medium', '2026-12-20 23:00+00', '2026-12-01 00:00+00'
    from instrument where key = 'BTCUSDT@binance-spot'$$,
  '23505', null, 'a checkpoint is one per level and last bar'
);

set local role authenticated;

select throws_ok(
  $$select * from swing_state$$, '42501', null, 'a signed-in browser cannot read swing_state'
);

select throws_ok(
  $$select * from pivot$$, '42501', null, 'a signed-in browser cannot read pivot'
);

select throws_ok(
  $$select * from swing_checkpoint$$, '42501', null, 'a signed-in browser cannot read swing_checkpoint'
);

select throws_ok(
  $$select * from candle_change$$, '42501', null, 'a signed-in browser cannot read candle_change'
);

select * from finish();
rollback;
