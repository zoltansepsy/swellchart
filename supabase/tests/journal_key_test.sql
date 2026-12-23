-- The journal's entry key (#34): one entry per user and key (run with `supabase test db`).
begin;
create extension if not exists pgtap with schema extensions;
select plan(6);

insert into auth.users (id, instance_id, aud, role, email) values
  ('61111111-1111-4111-8111-111111111111', '00000000-0000-0000-0000-000000000000',
   'authenticated', 'authenticated', 'key-owner@example.com'),
  ('62222222-2222-4222-8222-222222222222', '00000000-0000-0000-0000-000000000000',
   'authenticated', 'authenticated', 'key-friend@example.com');
insert into private.app_user (user_id, role, must_change_password) values
  ('61111111-1111-4111-8111-111111111111', 'trader', false),
  ('62222222-2222-4222-8222-222222222222', 'trader', false);
insert into instrument (symbol, venue, kind, tick_size) values ('KEYTEST', 'test', 'perp', 0.1);
insert into scenario (id, as_of, instrument_id, tf, degree, pattern, direction, position, labels,
  status, score, relative_confidence, invalidation, engine_version, settings_hash)
  select 'key-s1', '2026-12-21', id, '1d', 'Minor', 'impulse', 'up', 'in wave 3', '[]', 'active', 1,
    0.5, '{}', 'test', 'test' from instrument where key = 'KEYTEST@test-perp';
insert into trade_plan (user_id, scenario_id, scenario_as_of, instrument_id,
  analysis_instrument_id, tf, as_of, side, setup_type, entry_kind, entry, entry_price, stop,
  targets, rr_tp1, qty, leverage, risk_usd)
  select u, 'key-s1', '2026-12-21', i.id, i.id, '1d', '2026-12-21', 'long', 'wave_3', 'stop', '{}',
    100, 90, '[]', 2, 1, 1, 10
  from instrument i, unnest(array['61111111-1111-4111-8111-111111111111',
    '62222222-2222-4222-8222-222222222222']::uuid[]) as u
  where i.key = 'KEYTEST@test-perp';

select col_is_null('public', 'journal', 'entry_key', 'a key is optional');

select lives_ok(
  $$insert into journal (user_id, trade_plan_id, taken)
    select user_id, id, true from trade_plan, generate_series(1, 2)
    where user_id = '61111111-1111-4111-8111-111111111111'$$,
  'any number of entries without a key');

select lives_ok(
  $$insert into journal (user_id, trade_plan_id, taken, entry_key)
    select user_id, id, true, '7f000000-0000-4000-8000-000000000001' from trade_plan
    where user_id = '61111111-1111-4111-8111-111111111111'$$,
  'an entry with a key');

select throws_ok(
  $$insert into journal (user_id, trade_plan_id, taken, entry_key)
    select user_id, id, true, '7f000000-0000-4000-8000-000000000001' from trade_plan
    where user_id = '61111111-1111-4111-8111-111111111111'$$,
  '23505', null, 'the same user and key is stored once');

select lives_ok(
  $$insert into journal (user_id, trade_plan_id, taken, entry_key)
    select user_id, id, true, '7f000000-0000-4000-8000-000000000001' from trade_plan
    where user_id = '62222222-2222-4222-8222-222222222222'$$,
  'another member may use the same key');

select is(
  (select count(*) from information_schema.role_table_grants
   where table_schema = 'public' and table_name = 'journal'
     and grantee in ('anon', 'authenticated')),
  0::bigint, 'browsers hold nothing on the journal');

select * from finish();
rollback;
