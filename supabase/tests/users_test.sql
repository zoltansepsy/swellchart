-- Users and access: what the database itself guarantees (run with `supabase test db`).
begin;
create extension if not exists pgtap with schema extensions;
select plan(11);

-- An admin, a trader, a member who still has a one-time password, and a stranger.
insert into auth.users (id, instance_id, aud, role, email, encrypted_password) values
  ('11111111-1111-4111-8111-111111111111', '00000000-0000-0000-0000-000000000000',
   'authenticated', 'authenticated', 'owner@example.com', 'owner-hash'),
  ('22222222-2222-4222-8222-222222222222', '00000000-0000-0000-0000-000000000000',
   'authenticated', 'authenticated', 'friend@example.com', 'friend-hash'),
  ('33333333-3333-4333-8333-333333333333', '00000000-0000-0000-0000-000000000000',
   'authenticated', 'authenticated', 'new@example.com', 'one-time-hash'),
  ('44444444-4444-4444-8444-444444444444', '00000000-0000-0000-0000-000000000000',
   'authenticated', 'authenticated', 'stranger@example.com', 'stranger-hash');
insert into private.app_user (user_id, role, must_change_password) values
  ('11111111-1111-4111-8111-111111111111', 'admin', false),
  ('22222222-2222-4222-8222-222222222222', 'trader', false),
  ('33333333-3333-4333-8333-333333333333', 'trader', true);

insert into instrument (symbol, venue, kind, tick_size) values ('BTCUSDT', 'bybit', 'perp', 0.1);
insert into user_settings (user_id, data)
  values ('22222222-2222-4222-8222-222222222222', '{"risk": {"max_leverage": 4}}');
insert into user_watchlist (user_id, instrument_id)
  select '22222222-2222-4222-8222-222222222222', id from instrument;
insert into alert (user_id, type, dedupe_key)
  values ('22222222-2222-4222-8222-222222222222', 'new_plan', 'k');
insert into event (type, payload, user_id) values
  ('gap', '{"who": "shared"}', null),
  ('plan', '{"who": "owner"}', '11111111-1111-4111-8111-111111111111'),
  ('plan', '{"who": "friend"}', '22222222-2222-4222-8222-222222222222'),
  ('plan', '{"who": "new"}', '33333333-3333-4333-8333-333333333333');

-- Realtime reads `event` as the browser's role ------------------------------------------------

set local role authenticated;

select set_config('request.jwt.claims',
  '{"sub": "11111111-1111-4111-8111-111111111111", "role": "authenticated", "aal": "aal2"}', true);
select results_eq($$select payload ->> 'who' from event order by id$$,
  array['shared', 'owner'], 'the owner sees shared events and their own');

select set_config('request.jwt.claims',
  '{"sub": "22222222-2222-4222-8222-222222222222", "role": "authenticated", "aal": "aal2"}', true);
select results_eq($$select payload ->> 'who' from event order by id$$,
  array['shared', 'friend'], 'the friend sees shared events and their own');

select set_config('request.jwt.claims',
  '{"sub": "22222222-2222-4222-8222-222222222222", "role": "authenticated", "aal": "aal1"}', true);
select is_empty($$select 1 from event$$, 'a session without TOTP sees nothing');

select set_config('request.jwt.claims',
  '{"sub": "33333333-3333-4333-8333-333333333333", "role": "authenticated", "aal": "aal2"}', true);
select is_empty($$select 1 from event$$,
  'a member who has not replaced the one-time password sees nothing');

select set_config('request.jwt.claims',
  '{"sub": "44444444-4444-4444-8444-444444444444", "role": "authenticated", "aal": "aal2"}', true);
select is_empty($$select 1 from event$$, 'a signed-in user who is not a member sees nothing');

select set_config('request.jwt.claims',
  '{"sub": "22222222-2222-4222-8222-222222222222", "role": "authenticated", "aal": "aal2"}', true);
select throws_ok($$select * from user_settings$$, '42501', null,
  'personal tables are not readable from the browser, even one''s own rows');
select throws_ok($$select * from private.app_user$$, '42501', null,
  'the member list is not readable from the browser');

reset role;

-- Constraints ---------------------------------------------------------------------------------

select fk_ok('public', 'journal', array['trade_plan_id', 'user_id'],
  'public', 'trade_plan', array['id', 'user_id'],
  'a journal entry can only point at the same user''s plan');

select throws_ok($$insert into event (type, payload) values ('plan', '{}')$$, '23514', null,
  'plan and alert events must name their user');

-- Removing a user ------------------------------------------------------------------------------

delete from auth.users where id = '22222222-2222-4222-8222-222222222222';
select is(
  (select count(*)::int from private.app_user where user_id = '22222222-2222-4222-8222-222222222222')
  + (select count(*)::int from user_settings where user_id = '22222222-2222-4222-8222-222222222222')
  + (select count(*)::int from user_watchlist where user_id = '22222222-2222-4222-8222-222222222222')
  + (select count(*)::int from alert where user_id = '22222222-2222-4222-8222-222222222222')
  + (select count(*)::int from event where user_id = '22222222-2222-4222-8222-222222222222'),
  0, 'deleting the auth user deletes all of their personal rows');
select is((select count(*)::int from event where user_id is null), 1,
  'shared events stay');

select * from finish();
rollback;
