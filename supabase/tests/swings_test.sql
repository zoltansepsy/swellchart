-- Swing state (run with `supabase test db`).
begin;
create extension if not exists pgtap with schema extensions;
select plan(11);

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
      algorithm_version, first_bar, processed_through, trend, high_ts, high_price, high_threshold)
    select id, '1h', 'medium', '4atr', 'linear', 14, 1, '2026-12-21 10:00+00',
      '2026-12-21 20:00+00', 'up', '2026-12-21 18:00+00', 110, 4
    from instrument where key = 'BTCUSDT@binance-spot'$$,
  'a valid swing state inserts'
);

select throws_ok(
  $$insert into swing_state (instrument_id, tf, sensitivity, threshold, scale, atr_period,
      algorithm_version, first_bar, processed_through, trend, high_ts, high_price, high_threshold,
      low_ts, low_price, low_threshold)
    select id, '1h', 'fine', '4atr', 'linear', 14, 1, '2026-12-21 10:00+00',
      '2026-12-21 20:00+00', 'up', '2026-12-21 18:00+00', 110, 4,
      '2026-12-21 17:00+00', 100, 4
    from instrument where key = 'BTCUSDT@binance-spot'$$,
  '23514', null, 'an up trend has no low'
);

select throws_ok(
  $$insert into swing_state (instrument_id, tf, sensitivity, threshold, scale, atr_period,
      algorithm_version, first_bar, processed_through, trend)
    select id, '1h', 'fine', '4atr', 'linear', 14, 1, '2026-12-21 10:00+00',
      '2026-12-21 20:00+00', 'down'
    from instrument where key = 'BTCUSDT@binance-spot'$$,
  '23514', null, 'a down trend has a low'
);

select throws_ok(
  $$insert into swing_state (instrument_id, tf, sensitivity, threshold, scale, atr_period,
      algorithm_version, first_bar, processed_through)
    select id, '1h', 'fine', '4atr', 'ln', 14, 1, '2026-12-21 10:00+00', '2026-12-21 20:00+00'
    from instrument where key = 'BTCUSDT@binance-spot'$$,
  '23514', null, 'the scale is log or linear'
);

select throws_ok(
  $$insert into swing_state (instrument_id, tf, sensitivity, threshold, scale, atr_period,
      algorithm_version, first_bar, processed_through)
    select id, '1h', 'fine', '4atr', 'linear', 14, 1, '2026-12-22 10:00+00', '2026-12-21 20:00+00'
    from instrument where key = 'BTCUSDT@binance-spot'$$,
  '23514', null, 'the first bar is not after the last'
);

select throws_ok(
  $$insert into swing_state (instrument_id, tf, sensitivity, threshold, scale, atr_period,
      algorithm_version, first_bar, processed_through, high_ts, high_price)
    select id, '1h', 'fine', '4atr', 'linear', 14, 1, '2026-12-21 10:00+00',
      '2026-12-21 20:00+00', '2026-12-21 18:00+00', 110
    from instrument where key = 'BTCUSDT@binance-spot'$$,
  '23514', null, 'an extreme needs its threshold'
);

select throws_ok(
  $$insert into swing_state (instrument_id, tf, sensitivity, threshold, scale, atr_period,
      algorithm_version, first_bar, processed_through)
    select id, '1h', 'fine', '4atr', 'linear', 1, 1, '2026-12-21 10:00+00', '2026-12-21 20:00+00'
    from instrument where key = 'BTCUSDT@binance-spot'$$,
  '23514', null, 'the ATR period is at least 2'
);

set local role authenticated;

select throws_ok(
  $$select * from swing_state$$, '42501', null, 'a signed-in browser cannot read swing_state'
);

select throws_ok(
  $$select * from pivot$$, '42501', null, 'a signed-in browser cannot read pivot'
);

select * from finish();
rollback;
