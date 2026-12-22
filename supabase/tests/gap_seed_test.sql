-- Seed gap rows (run with `supabase test db`).
begin;
create extension if not exists pgtap with schema extensions;
select plan(6);

select has_index('public', 'gap', 'gap_seed_idx', 'seed rows are unique per instrument and date');

select lives_ok(
  $$insert into gap (instrument_id, kind, tier, formed_at, fill_target, source, notes)
    select id, 'cme_session', 'primary', '2024-02-12 00:00+00', 47770, 'seed', 'Seed list: open'
    from instrument where key = 'BTCUSDT@binance-spot'$$,
  'a seed row has no direction or zone'
);

select throws_ok(
  $$insert into gap (instrument_id, kind, tier, formed_at, fill_target, source)
    select id, 'cme_session', 'primary', '2024-02-12 00:00+00', 47771, 'seed'
    from instrument where key = 'BTCUSDT@binance-spot'$$,
  '23505', null, 'a second seed row for the same instrument and date'
);

select lives_ok(
  $$insert into gap (instrument_id, kind, tier, formed_at, direction, zone_low, zone_high, fill_target)
    select id, 'cme_session', 'primary', '2024-02-12 00:00+00', 'up', 100, 101, 100
    from instrument where key = 'BTCUSDT@binance-spot'$$,
  'a computed row at the same time lives next to the seed'
);

select throws_ok(
  $$insert into gap (instrument_id, kind, tier, tf, formed_at, fill_target, source)
    select id, 'fvg', 'minor', '1h', '2024-02-13 00:00+00', 47770, 'seed'
    from instrument where key = 'BTCUSDT@binance-spot'$$,
  '23514', null, 'a seed row is never an FVG'
);

select throws_ok(
  $$insert into gap (instrument_id, kind, tier, formed_at, fill_target, source, session_break_id)
    select i.id, 'cme_session', 'primary', '2024-02-14 00:00+00', 47770, 'seed', 1
    from instrument i where i.key = 'BTCUSDT@binance-spot'$$,
  '23514', null, 'a seed row has no stored break'
);

select * from finish();
rollback;
