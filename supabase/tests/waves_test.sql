-- Wave search tables (run with `supabase test db`).
begin;
create extension if not exists pgtap with schema extensions;
select plan(16);

select ok(
  (select relrowsecurity from pg_class where oid = 'public.scenario_head'::regclass),
  'row level security is on for scenario_head'
);
select ok(
  (select relrowsecurity from pg_class where oid = 'public.wave_state'::regclass),
  'row level security is on for wave_state'
);

select is_empty(
  $$select 1 from information_schema.role_table_grants
    where table_schema = 'public'
      and table_name in ('scenario', 'scenario_event', 'scenario_head', 'wave_state')
      and grantee in ('anon', 'authenticated')$$,
  'browsers have no grants on the wave tables'
);
select ok(
  not has_sequence_privilege('authenticated', 'public.scenario_seq', 'usage'),
  'browsers cannot use the scenario sequence'
);

create temp table inst as select id from instrument where key = 'BTCUSDT@binance-spot';

select throws_ok(
  $$insert into scenario (id, as_of, instrument_id, tf, degree, pattern, direction, position,
      labels, status, rank, score, relative_confidence, invalidation, engine_version, settings_hash)
    select 'x-1', '2026-12-22 10:00+00', id, '1h', 'Minor', 'impulse', 'up', 'p', '{}', 'active', 0,
      0.5, 0.5, '{}', '0.1.0', 'h' from inst$$,
  '23514', null, 'a rank starts at 1'
);

select lives_ok(
  $$insert into scenario (id, as_of, instrument_id, tf, degree, pattern, direction, position,
      labels, status, rank, score, relative_confidence, invalidation, engine_version, settings_hash)
    select 'x-1', '2026-12-22 10:00+00', id, '1h', 'Minor', 'impulse', 'up', 'p', '{}', 'active', 1,
      0.5, 0.5, '{}', '0.1.0', 'h' from inst$$,
  'a valid snapshot inserts'
);

select throws_ok(
  $$insert into scenario_head (id, instrument_id, tf, status, rank, current, first_as_of, as_of,
      fingerprint)
    select 'x-1', id, '1h', 'bogus', 1, true, '2026-12-22 10:00+00', '2026-12-22 10:00+00', 'f'
    from inst$$,
  '23514', null, 'a head has a known status'
);
select throws_ok(
  $$insert into scenario_head (id, instrument_id, tf, status, rank, current, first_as_of, as_of,
      fingerprint)
    select 'x-1', id, '1h', 'invalidated', null, true, '2026-12-22 10:00+00',
      '2026-12-22 10:00+00', 'f' from inst$$,
  '23514', null, 'an invalidated scenario is not current'
);
select throws_ok(
  $$insert into scenario_head (id, instrument_id, tf, status, rank, current, first_as_of, as_of,
      fingerprint)
    select 'x-1', id, '1h', 'active', 1, true, '2026-12-22 11:00+00', '2026-12-22 10:00+00', 'f'
    from inst$$,
  '23514', null, 'the first as_of is not after the latest'
);
select throws_ok(
  $$insert into scenario_head (id, instrument_id, tf, status, rank, current, first_as_of, as_of,
      fingerprint)
    select 'x-1', id, '1h', 'active', 1, true, '2026-12-22 09:00+00', '2026-12-22 09:00+00', 'f'
    from inst$$,
  '23503', null, 'a head points at an existing snapshot'
);

select throws_ok(
  $$insert into scenario_head (id, instrument_id, tf, status, rank, current, first_as_of, as_of,
      fingerprint, left_as_of)
    select 'x-1', id, '1h', 'active', 1, true, '2026-12-22 10:00+00', '2026-12-22 10:00+00', 'f',
      '2026-12-22 10:00+00' from inst$$,
  '23514', null, 'a scenario in the set has not left it'
);

select lives_ok(
  $$insert into scenario_head (id, instrument_id, tf, status, rank, current, first_as_of, as_of,
      fingerprint)
    select 'x-1', id, '1h', 'active', 1, true, '2026-12-22 10:00+00', '2026-12-22 10:00+00', 'f'
    from inst$$,
  'a valid head inserts'
);

select throws_ok(
  $$insert into scenario_event (scenario_id, ts, type) values ('nope', now(), 'created')$$,
  '23503', null, 'an event needs a known scenario'
);
select lives_ok(
  $$insert into scenario_event (scenario_id, ts, type) values ('x-1', now(), 'created')$$,
  'a valid event inserts'
);

select throws_ok(
  $$insert into wave_state (instrument_id, tf, as_of, engine_version, settings_hash, restarted_on,
      search) select id, '1m', now(), '0.1.0', 'h', current_date, '{}' from inst$$,
  '23514', null, 'wave state is not kept for 1m'
);
select lives_ok(
  $$insert into wave_state (instrument_id, tf, as_of, engine_version, settings_hash, restarted_on,
      search) select id, '1h', now(), '0.1.0', 'h', current_date, '{}' from inst$$,
  'a valid wave state inserts'
);

select * from finish();
rollback;
