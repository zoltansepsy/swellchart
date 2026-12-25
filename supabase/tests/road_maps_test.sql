-- Road maps: what the database itself guarantees (run with `supabase test db`).
begin;
create extension if not exists pgtap with schema extensions;
select plan(34);

insert into auth.users (id, instance_id, aud, role, email, encrypted_password) values
  ('a1111111-1111-4111-8111-111111111111', '00000000-0000-0000-0000-000000000000',
   'authenticated', 'authenticated', 'roadmap@example.com', 'hash'),
  ('b2222222-2222-4222-8222-222222222222', '00000000-0000-0000-0000-000000000000',
   'authenticated', 'authenticated', 'other-roadmap@example.com', 'hash');
insert into private.app_user (user_id, role, must_change_password, one_time_password_digest) values
  ('a1111111-1111-4111-8111-111111111111', 'trader', false, null),
  ('b2222222-2222-4222-8222-222222222222', 'trader', false, null);
insert into instrument (symbol, venue, kind, tick_size) values ('RMTEST', 'test', 'spot', 0.01);

-- Access --------------------------------------------------------------------------------------

select ok(
  (select bool_and(relrowsecurity) from pg_class
    where oid in ('public.road_map'::regclass, 'public.road_map_stage'::regclass)),
  'row level security is on for road maps and their stages');
select is_empty(
  $$select 1 from information_schema.role_table_grants
    where table_schema = 'public' and table_name in ('road_map', 'road_map_stage')
      and grantee in ('anon', 'authenticated')$$,
  'browsers have no grants on road maps');

-- road_map ------------------------------------------------------------------------------------

select lives_ok($$
  insert into road_map (user_id, instrument_id, name, reversal, evaluated_through)
  select 'a1111111-1111-4111-8111-111111111111', id, 'Crash and recovery', 0.1, now()
  from instrument where symbol = 'RMTEST'
$$, 'a valid road map inserts');

prepare map_id as select id from road_map where name = 'Crash and recovery';

-- A changed copy of the valid row must be refused.
create function pg_temp.bad_map(change text) returns text language sql as $f$
  select format('update road_map set %s where name = %L', change, 'Crash and recovery')
$f$;

select throws_ok(pg_temp.bad_map($$name = ''$$), '23514', null, 'an empty name is refused');
select throws_ok(pg_temp.bad_map($$reversal = 0.005$$), '23514', null, 'a small turn is refused');
select throws_ok(pg_temp.bad_map($$reversal = 'NaN'$$), '23514', null, 'NaN is refused');
select throws_ok(pg_temp.bad_map($$active_stage = 13$$), '23514', null, 'stage 13 is refused');
select throws_ok(pg_temp.bad_map($$status = 'paused'$$), '23514', null, 'an unknown status is refused');
select throws_ok(pg_temp.bad_map($$status = 'cancelled'$$), '23514', null,
  'a cancelled map without its level is refused');
select throws_ok(pg_temp.bad_map($$cancel_level = 1, cancel_side = 'above', cancel_own = true$$),
  '23514', null, 'a level without a cancelled status is refused');
select throws_ok(
  pg_temp.bad_map($$status = 'cancelled', cancel_level = 'Infinity', cancel_side = 'above', cancel_own = true$$),
  '23514', null, 'an infinite level is refused');
select lives_ok(
  pg_temp.bad_map($$status = 'cancelled', cancel_level = 64603.12, cancel_side = 'above', cancel_own = true$$),
  'a cancelled map says why');

-- road_map_stage ------------------------------------------------------------------------------

create function pg_temp.stage(n int, columns text, "values" text, owner text default 'a1111111-1111-4111-8111-111111111111')
returns text language sql as $f$
  select format(
    'insert into road_map_stage (road_map_id, user_id, position, %s) '
    'select id, %L::uuid, %s, %s from road_map where name = %L',
    columns, owner, n, "values", 'Crash and recovery')
$f$;

select lives_ok(
  pg_temp.stage(1, 'direction, zone_low, zone_high, cancel_above', $$'down', 31000, 33000, 64603.12$$),
  'a closed zone inserts');
select lives_ok(pg_temp.stage(2, 'direction, zone_low', $$'up', 126199.63$$), 'an open-ended zone inserts');
select throws_ok(pg_temp.stage(13, 'direction, zone_low', $$'up', 1$$), '23514', null, 'position 13');
select throws_ok(pg_temp.stage(3, 'direction, zone_low', $$'left', 1$$), '23514', null, 'an unknown direction');
select throws_ok(pg_temp.stage(3, 'direction, zone_high', $$'up', 1$$), '23514', null, 'up without a lower price');
select throws_ok(pg_temp.stage(3, 'direction, zone_low', $$'down', 1$$), '23514', null, 'down without an upper price');
select throws_ok(pg_temp.stage(3, 'direction, zone_low, zone_high', $$'up', 2, 2$$), '23514', null, 'an empty zone');
select throws_ok(pg_temp.stage(3, 'direction, zone_low', $$'up', 'NaN'$$), '23514', null, 'a NaN price');
select throws_ok(pg_temp.stage(3, 'direction, zone_low', $$'up', 'Infinity'$$), '23514', null, 'an infinite price');
select throws_ok(pg_temp.stage(3, 'direction, zone_low, window_from, window_to', $$'up', 1, '2027-02-01', '2027-01-01'$$),
  '23514', null, 'a window that ends before it starts');
select throws_ok(pg_temp.stage(3, 'direction, zone_low, zone_high, cancel_above', $$'up', 1, 3, 2$$),
  '23514', null, 'a cancel level inside the zone');
select throws_ok(pg_temp.stage(3, 'direction, zone_low, cancel_above', $$'up', 1, 5$$),
  '23514', null, 'a cancel level on the open side');
select throws_ok(pg_temp.stage(3, 'direction, zone_low, entered_at', $$'up', 1, now()$$),
  '23514', null, 'reached without an extreme');
select throws_ok(pg_temp.stage(3, 'direction, zone_low, done_at', $$'up', 1, now()$$),
  '23514', null, 'done without saying by what');
select throws_ok(pg_temp.stage(3, 'direction, zone_low, done_at, done_by', $$'up', 1, now(), 'magic'$$),
  '23514', null, 'an unknown done_by');
select throws_ok(pg_temp.stage(3, 'direction, zone_low', $$'up', 1$$, 'b2222222-2222-4222-8222-222222222222'),
  '23503', null, 'a stage under another member''s id is refused');

-- Events --------------------------------------------------------------------------------------

select throws_ok(
  $$insert into event (type, ref_id, payload) values ('road_map', '1', '{}')$$,
  '23514', null, 'a road map event needs a member');

-- Alerts --------------------------------------------------------------------------------------

create function pg_temp.told(kind text, key text) returns text language sql as $f$
  select format('insert into alert (user_id, type, dedupe_key, summary, message) values '
    '(%L, %L, %L, ''s'', ''m'')', 'a1111111-1111-4111-8111-111111111111', kind, key);
$f$;
select lives_ok(pg_temp.told('road_map_zone', 'road_map:1:1:entered:1'), 'a road map alert is stored');
select throws_ok(pg_temp.told('road_map_zone', 'road_map:1:1:entered:1'), '23505', null,
  'the same transition is not stored twice');
select lives_ok(pg_temp.told('road_map_zone', 'road_map:1:1:entered:2'), 'a second visit is another one');

-- Cascades ------------------------------------------------------------------------------------

delete from road_map where name = 'Crash and recovery';
select is_empty($$select 1 from road_map_stage$$, 'deleting the map removes its stages');
insert into road_map (user_id, instrument_id, name, reversal, evaluated_through)
  select 'a1111111-1111-4111-8111-111111111111', id, 'Crash and recovery', 0.1, now()
  from instrument where symbol = 'RMTEST';
insert into road_map_stage (road_map_id, user_id, position, direction, zone_low)
  select id, user_id, 1, 'up', 1 from road_map;
delete from private.app_user where user_id = 'a1111111-1111-4111-8111-111111111111';
select is_empty($$select 1 from road_map union all select 1 from road_map_stage$$,
  'removing the member removes their road maps');

select * from finish();
rollback;
