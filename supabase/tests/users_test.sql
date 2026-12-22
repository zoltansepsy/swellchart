-- Users and access: what the database itself guarantees (run with `supabase test db`).
begin;
create extension if not exists pgtap with schema extensions;
select plan(22);

-- An admin, a trader, a member who still has a one-time password, and a stranger, each signed in.
insert into auth.users (id, instance_id, aud, role, email, encrypted_password) values
  ('11111111-1111-4111-8111-111111111111', '00000000-0000-0000-0000-000000000000',
   'authenticated', 'authenticated', 'owner@example.com', 'owner-hash'),
  ('22222222-2222-4222-8222-222222222222', '00000000-0000-0000-0000-000000000000',
   'authenticated', 'authenticated', 'friend@example.com', 'friend-hash'),
  ('33333333-3333-4333-8333-333333333333', '00000000-0000-0000-0000-000000000000',
   'authenticated', 'authenticated', 'new@example.com', 'one-time-hash'),
  ('44444444-4444-4444-8444-444444444444', '00000000-0000-0000-0000-000000000000',
   'authenticated', 'authenticated', 'stranger@example.com', 'stranger-hash'),
  ('55555555-5555-4555-8555-555555555555', '00000000-0000-0000-0000-000000000000',
   'authenticated', 'authenticated', 'invited@example.com', 'invite-hash');
insert into auth.sessions (id, user_id) values
  ('a1111111-1111-4111-8111-111111111111', '11111111-1111-4111-8111-111111111111'),
  ('a2222222-2222-4222-8222-222222222222', '22222222-2222-4222-8222-222222222222'),
  ('a3333333-3333-4333-8333-333333333333', '33333333-3333-4333-8333-333333333333'),
  ('a4444444-4444-4444-8444-444444444444', '44444444-4444-4444-8444-444444444444');
insert into private.app_user (user_id, role, must_change_password, one_time_password_digest)
values
  ('11111111-1111-4111-8111-111111111111', 'admin', false, null),
  ('22222222-2222-4222-8222-222222222222', 'trader', false, null),
  ('33333333-3333-4333-8333-333333333333', 'trader', true, private.password_digest('one-time-hash'));

insert into instrument (symbol, venue, kind, tick_size) values ('BTCUSDT', 'bybit', 'perp', 0.1)
  on conflict (symbol, venue, kind) do nothing;
insert into scenario (id, as_of, instrument_id, tf, degree, pattern, direction, position, labels,
  status, score, relative_confidence, invalidation, engine_version, settings_hash)
  select 's1', '2026-12-21', id, '1d', 'Minor', 'impulse', 'up', 'in wave 3', '[]', 'active', 1,
    0.5, '{}', 'test', 'test' from instrument where key = 'BTCUSDT@bybit-perp';
insert into trade_plan (user_id, scenario_id, scenario_as_of, instrument_id,
  analysis_instrument_id, tf, as_of, side, setup_type, entry_kind, entry, entry_price, stop,
  targets, rr_tp1, qty, leverage, risk_usd)
  select u, 's1', '2026-12-21', i.id, i.id, '1d', '2026-12-21', 'long', 'wave_3', 'stop', '{}',
    100, 90, '[]', 2, 1, 1, 10
  from instrument i, unnest(array['11111111-1111-4111-8111-111111111111',
    '22222222-2222-4222-8222-222222222222']::uuid[]) as u
  where i.key = 'BTCUSDT@bybit-perp';
insert into journal (user_id, trade_plan_id, taken)
  select user_id, id, true from trade_plan where user_id = '22222222-2222-4222-8222-222222222222';
insert into user_settings (user_id, data)
  values ('22222222-2222-4222-8222-222222222222', '{"risk": {"max_leverage": 4}}');
insert into user_watchlist (user_id, instrument_id)
  select '22222222-2222-4222-8222-222222222222', id from instrument where key = 'BTCUSDT@bybit-perp';
insert into alert (user_id, type, dedupe_key)
  values ('22222222-2222-4222-8222-222222222222', 'new_plan', 'k');
insert into event (type, payload, user_id) values
  ('gap', '{"who": "shared"}', null),
  ('plan', '{"who": "owner"}', '11111111-1111-4111-8111-111111111111'),
  ('plan', '{"who": "friend"}', '22222222-2222-4222-8222-222222222222'),
  ('plan', '{"who": "new"}', '33333333-3333-4333-8333-333333333333');

-- Realtime reads `event` as the browser's role ------------------------------------------------

set local role authenticated;

select set_config('request.jwt.claims', '{"sub": "11111111-1111-4111-8111-111111111111",
  "session_id": "a1111111-1111-4111-8111-111111111111", "role": "authenticated", "aal": "aal2"}',
  true);
select results_eq($$select payload ->> 'who' from event order by id$$,
  array['shared', 'owner'], 'the owner sees shared events and their own');

select set_config('request.jwt.claims', '{"sub": "22222222-2222-4222-8222-222222222222",
  "session_id": "a2222222-2222-4222-8222-222222222222", "role": "authenticated", "aal": "aal2"}',
  true);
select results_eq($$select payload ->> 'who' from event order by id$$,
  array['shared', 'friend'], 'the friend sees shared events and their own');

select set_config('request.jwt.claims', '{"sub": "22222222-2222-4222-8222-222222222222",
  "session_id": "a2222222-2222-4222-8222-222222222222", "role": "authenticated", "aal": "aal1"}',
  true);
select is_empty($$select 1 from event$$, 'a session without TOTP sees nothing');

select set_config('request.jwt.claims', '{"sub": "22222222-2222-4222-8222-222222222222",
  "session_id": "b2222222-2222-4222-8222-222222222222", "role": "authenticated", "aal": "aal2"}',
  true);
select is_empty($$select 1 from event$$,
  'a token whose session was signed out (for example by a reset) sees nothing');

select set_config('request.jwt.claims', '{"sub": "33333333-3333-4333-8333-333333333333",
  "session_id": "a3333333-3333-4333-8333-333333333333", "role": "authenticated", "aal": "aal2"}',
  true);
select is_empty($$select 1 from event$$,
  'a member who has not replaced the one-time password sees nothing');

select set_config('request.jwt.claims', '{"sub": "44444444-4444-4444-8444-444444444444",
  "session_id": "a4444444-4444-4444-8444-444444444444", "role": "authenticated", "aal": "aal2"}',
  true);
select is_empty($$select 1 from event$$, 'a signed-in user who is not a member sees nothing');

select set_config('request.jwt.claims', '{"sub": "22222222-2222-4222-8222-222222222222",
  "session_id": "a2222222-2222-4222-8222-222222222222", "role": "authenticated", "aal": "aal2"}',
  true);
select throws_ok($$select * from user_settings$$, '42501', null,
  'personal tables are not readable from the browser, even one''s own rows');
select throws_ok($$select * from private.app_user$$, '42501', null,
  'the member list is not readable from the browser');

reset role;

-- Constraints ---------------------------------------------------------------------------------

select fk_ok('public', 'journal', array['trade_plan_id', 'user_id'],
  'public', 'trade_plan', array['id', 'user_id'],
  'a journal entry points at a plan together with its user');
select throws_ok($$
  insert into journal (user_id, trade_plan_id, taken)
  select '11111111-1111-4111-8111-111111111111', id, true from trade_plan
  where user_id = '22222222-2222-4222-8222-222222222222'
$$, '23503', null, 'a journal entry cannot point at another user''s plan');
select throws_ok($$insert into event (type, payload) values ('plan', '{}')$$, '23514', null,
  'plan and alert events must name their user');
select throws_ok($$
  update private.app_user set must_change_password = true
  where user_id = '22222222-2222-4222-8222-222222222222'
$$, '23514', null, 'a member waiting for a new password always has a one-time password digest');

-- The API's membership functions ----------------------------------------------------------------

select is(private.session_active('22222222-2222-4222-8222-222222222222',
  'a2222222-2222-4222-8222-222222222222'), true, 'a live session is active');
select is(
  private.session_active('22222222-2222-4222-8222-222222222222',
    'b2222222-2222-4222-8222-222222222222')
  or private.session_active('11111111-1111-4111-8111-111111111111',
    'a2222222-2222-4222-8222-222222222222'),
  false, 'an unknown session, or another user''s, is not');

select is(private.add_member('99999999-9999-4999-8999-999999999999', 'trader', null, true), null,
  'add_member finds no Supabase user to add');
select is(private.add_member('55555555-5555-4555-8555-555555555555', 'trader', 'Invited', true),
  true, 'add_member adds an invited user');
select is(private.confirm_password_changed('55555555-5555-4555-8555-555555555555'), null,
  'the account stays locked while the password is still the one-time password');
update auth.users set encrypted_password = 'their-own-hash'
  where id = '55555555-5555-4555-8555-555555555555';
select is(private.confirm_password_changed('55555555-5555-4555-8555-555555555555'), true,
  'a new password unlocks the account');
select is((select must_change_password from private.app_user
  where user_id = '55555555-5555-4555-8555-555555555555'), false,
  'and the member no longer has to change it');
update auth.users set encrypted_password = 'reset-hash'
  where id = '55555555-5555-4555-8555-555555555555';
select private.require_password_change('55555555-5555-4555-8555-555555555555');
select is(private.confirm_password_changed('55555555-5555-4555-8555-555555555555'), null,
  'after a reset the account is locked again until the password changes');

-- Removing a user ------------------------------------------------------------------------------

delete from auth.users where id = '22222222-2222-4222-8222-222222222222';
select is(
  (select count(*)::int from private.app_user where user_id = '22222222-2222-4222-8222-222222222222')
  + (select count(*)::int from user_settings where user_id = '22222222-2222-4222-8222-222222222222')
  + (select count(*)::int from user_watchlist where user_id = '22222222-2222-4222-8222-222222222222')
  + (select count(*)::int from trade_plan where user_id = '22222222-2222-4222-8222-222222222222')
  + (select count(*)::int from journal where user_id = '22222222-2222-4222-8222-222222222222')
  + (select count(*)::int from alert where user_id = '22222222-2222-4222-8222-222222222222')
  + (select count(*)::int from event where user_id = '22222222-2222-4222-8222-222222222222'),
  0, 'deleting the auth user deletes all of their personal rows');
select is(
  (select count(*)::int from event where user_id is null)
  + (select count(*)::int from trade_plan where user_id = '11111111-1111-4111-8111-111111111111'),
  2, 'shared events and other users'' rows stay');

select * from finish();
rollback;
