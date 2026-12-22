-- Gap fill tracking and FVG constraints (run with `supabase test db`).
begin;
create extension if not exists pgtap with schema extensions;
select plan(15);

select ok(
  (select relrowsecurity from pg_class where oid = 'public.gap_fill'::regclass)
  and (select relrowsecurity from pg_class where oid = 'public.gap_fill_watermark'::regclass),
  'row level security is on for both fill tables'
);

select is_empty(
  $$select 1 from information_schema.role_table_grants
    where table_schema = 'public' and table_name in ('gap_fill', 'gap_fill_watermark')
      and grantee in ('anon', 'authenticated')$$,
  'browsers have no grants on the fill tables'
);

select throws_ok(
  $$insert into gap (instrument_id, kind, tier, formed_at, direction, zone_low, zone_high, fill_target)
    select id, 'fvg', 'minor', '2026-12-21 10:00+00', 'up', 100, 101, 100
    from instrument where key = 'BTCUSDT@binance-spot'$$,
  '23514', null, 'an FVG has a timeframe'
);

select throws_ok(
  $$insert into gap (instrument_id, kind, tier, tf, formed_at, direction, zone_low, zone_high, fill_target)
    select id, 'cme_session', 'primary', '1h', '2026-12-21 10:00+00', 'up', 100, 101, 100
    from instrument where key = 'BTCUSDT@binance-spot'$$,
  '23514', null, 'a session gap has no timeframe'
);

select lives_ok(
  $$insert into gap (instrument_id, kind, tier, tf, formed_at, direction, zone_low, zone_high, fill_target)
    select id, 'fvg', 'minor', '1h', '2026-12-21 10:00+00', 'up', 100, 101, 100
    from instrument where key = 'BTCUSDT@binance-spot'$$,
  'a valid FVG inserts'
);

select throws_ok(
  $$insert into gap (instrument_id, kind, tier, tf, formed_at, direction, zone_low, zone_high, fill_target)
    select id, 'fvg', 'minor', '1h', '2026-12-21 10:00+00', 'down', 102, 103, 103
    from instrument where key = 'BTCUSDT@binance-spot'$$,
  '23505', null, 'one FVG per candle'
);

select lives_ok(
  $$insert into gap_fill (gap_id, formed_at, direction, zone_low, zone_high, fill_target,
      checkpoint_at, seg_low, seg_high, deepest, farthest)
    select id, formed_at, direction, zone_low, zone_high, fill_target, formed_at, 101, 101, 101, 101
    from gap where kind = 'fvg' and tf = '1h' and formed_at = '2026-12-21 10:00+00'$$,
  'a valid fill checkpoint inserts'
);

select throws_ok(
  $$insert into gap_fill (gap_id, formed_at, direction, zone_low, zone_high, fill_target,
      checkpoint_at, seg_low, seg_high, deepest, farthest)
    select id, formed_at, direction, zone_low, zone_high, fill_target, formed_at, 101, 101, 101, 101
    from gap where kind = 'fvg' and tf = '1h' and formed_at = '2026-12-21 10:00+00'$$,
  '23505', null, 'one checkpoint per gap'
);

select throws_ok(
  $$insert into gap_fill (gap_id, formed_at, direction, zone_low, zone_high, fill_target,
      checkpoint_at, seg_low, seg_high, deepest, farthest)
    select id + 1000000, '2026-12-21 10:00+00', 'up', 100, 101, 100, '2026-12-21 10:00+00', 101, 101, 101, 101
    from gap where kind = 'fvg' and tf = '1h' and formed_at = '2026-12-21 10:00+00'$$,
  '23503', null, 'a checkpoint needs its gap'
);

-- Check constraints fire before the primary key, so these can reuse the FVG's id.
select throws_ok(
  $$insert into gap_fill (gap_id, formed_at, direction, zone_low, zone_high, fill_target,
      checkpoint_at, seg_low, seg_high, deepest, farthest)
    select id, formed_at, 'up', 100, 101, 100.5, formed_at, 101, 101, 101, 101
    from gap where kind = 'fvg' and tf = '1h' and formed_at = '2026-12-21 10:00+00'$$,
  '23514', null, 'the target is a zone edge'
);

select throws_ok(
  $$insert into gap_fill (gap_id, formed_at, direction, zone_low, zone_high, fill_target,
      checkpoint_at, seg_low, seg_high, deepest, farthest)
    select id, formed_at, 'up', 100, 101, 100, formed_at, 102, 101, 101, 101
    from gap where kind = 'fvg' and tf = '1h' and formed_at = '2026-12-21 10:00+00'$$,
  '23514', null, 'the segment range is ordered'
);

select throws_ok(
  $$insert into gap_fill (gap_id, formed_at, direction, zone_low, zone_high, fill_target,
      checkpoint_at, seg_low, seg_high, deepest, farthest)
    select id, formed_at, 'sideways', 100, 101, 100, formed_at, 101, 101, 101, 101
    from gap where kind = 'fvg' and tf = '1h' and formed_at = '2026-12-21 10:00+00'$$,
  '23514', null, 'the direction is up or down'
);

select lives_ok(
  $$delete from gap where kind = 'fvg' and tf = '1h' and formed_at = '2026-12-21 10:00+00'$$,
  'deleting the gap deletes its checkpoint'
);

select is_empty(
  $$select 1 from gap_fill$$,
  'the checkpoint went with the gap'
);

select throws_ok(
  $$insert into gap_fill_watermark (instrument_id, tracked_until) values (-1, now())$$,
  '23503', null, 'a watermark needs its instrument'
);

select * from finish();
rollback;
