-- Wave nesting (run with `supabase test db`).
begin;
create extension if not exists pgtap with schema extensions;
select plan(3);

select ok(
  exists (
    select 1 from pg_constraint
    where conrelid = 'public.scenario'::regclass
      and conname = 'scenario_parent_not_self' and contype = 'c'
  ),
  'a check keeps a snapshot from being its own parent'
);

create temp table inst as select id from instrument where key = 'BTCUSDT@binance-spot';

select throws_ok(
  $$insert into scenario (id, as_of, instrument_id, tf, degree, pattern, direction, position,
      labels, status, rank, score, relative_confidence, invalidation, engine_version,
      settings_hash, parent_id)
    select 'n-1', '2026-12-22 10:00+00', id, '1h', 'Minor', 'impulse', 'up', 'p', '{}', 'active',
      1, 0.5, 0.5, '{}', '0.1.0', 'h', 'n-1' from inst$$,
  '23514', null, 'a snapshot cannot name itself as its parent'
);

select lives_ok(
  $$insert into scenario (id, as_of, instrument_id, tf, degree, pattern, direction, position,
      labels, status, rank, score, relative_confidence, invalidation, engine_version,
      settings_hash, parent_id)
    select 'n-1', '2026-12-22 10:00+00', id, '1h', 'Minor', 'impulse', 'up', 'p', '{}', 'active',
      1, 0.5, 0.5, '{}', '0.1.0', 'h', null from inst$$,
  'a snapshot without a parent inserts'
);

select * from finish();
rollback;
