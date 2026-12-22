-- Telegram alerts and chat links (#26): access, constraints and the link-code functions
-- (run with `supabase test db`).
begin;
create extension if not exists pgtap with schema extensions;
select plan(43);

insert into auth.users (id, instance_id, aud, role, email, encrypted_password) values
  ('11111111-1111-4111-8111-111111111111', '00000000-0000-0000-0000-000000000000',
   'authenticated', 'authenticated', 'owner@example.com', 'owner-hash'),
  ('22222222-2222-4222-8222-222222222222', '00000000-0000-0000-0000-000000000000',
   'authenticated', 'authenticated', 'friend@example.com', 'friend-hash');
insert into auth.sessions (id, user_id) values
  ('a1111111-1111-4111-8111-111111111111', '11111111-1111-4111-8111-111111111111'),
  ('a2222222-2222-4222-8222-222222222222', '22222222-2222-4222-8222-222222222222');
insert into private.app_user (user_id, role, must_change_password) values
  ('11111111-1111-4111-8111-111111111111', 'admin', false),
  ('22222222-2222-4222-8222-222222222222', 'trader', false);
insert into event (type, payload, user_id) values
  ('alert', '{"who": "owner"}', '11111111-1111-4111-8111-111111111111'),
  ('alert', '{"who": "friend"}', '22222222-2222-4222-8222-222222222222');

-- Tables, RLS and grants ------------------------------------------------------------------------

select has_table('public', t, t || ' exists') from unnest(array['telegram_link',
  'telegram_link_code', 'telegram_bot_state', 'alert_cursor', 'alert_event_done',
  'alert_gap_proximity']) as t;
select is(
  (select count(*)::int from pg_class where relrowsecurity and relnamespace = 'public'::regnamespace
   and relname in ('telegram_link', 'telegram_link_code', 'telegram_bot_state', 'alert_cursor',
     'alert_event_done', 'alert_gap_proximity')),
  6, 'RLS is on for every new table');
select table_privs_are('public', t, r, array[]::text[], r || ' has nothing on ' || t)
  from unnest(array['telegram_link', 'telegram_link_code', 'telegram_bot_state', 'alert_cursor',
    'alert_event_done', 'alert_gap_proximity']) as t,
  unnest(array['anon', 'authenticated']) as r;
select policies_are('public', t, array['own rows'], t || ' has its own-rows policy')
  from unnest(array['telegram_link', 'telegram_link_code', 'alert_gap_proximity']) as t;

set local role authenticated;
select set_config('request.jwt.claims', '{"sub": "22222222-2222-4222-8222-222222222222",
  "session_id": "a2222222-2222-4222-8222-222222222222", "role": "authenticated", "aal": "aal2"}',
  true);
select throws_ok($$select * from telegram_link$$, '42501', null,
  'chat links are not readable from the browser');
select results_eq($$select payload ->> 'who' from event where type = 'alert'$$, array['friend'],
  'a user sees only their own alert events');
reset role;

-- Alert constraints -----------------------------------------------------------------------------

select throws_ok($$insert into alert (user_id, type, dedupe_key)
  values ('22222222-2222-4222-8222-222222222222', 'nope', 'k')$$, '23514', null,
  'an unknown alert type is refused');
select throws_ok($$insert into alert (user_id, type, dedupe_key, status)
  values ('22222222-2222-4222-8222-222222222222', 'test', 'k', 'nope')$$, '23514', null,
  'an unknown status is refused');
select throws_ok($$insert into alert (user_id, type, dedupe_key, reason)
  values ('22222222-2222-4222-8222-222222222222', 'test', 'k', 'nope')$$, '23514', null,
  'an unknown reason is refused');
select throws_ok($$insert into alert (user_id, type, dedupe_key, channel)
  values ('22222222-2222-4222-8222-222222222222', 'test', 'k', 'email')$$, '23514', null,
  'an unknown channel is refused');
select throws_ok($$insert into alert (user_id, type, dedupe_key, status)
  values ('22222222-2222-4222-8222-222222222222', 'test', 'k', 'sent')$$, '23514', null,
  'a sent alert needs its time');

insert into alert (user_id, type, dedupe_key, event_id)
  select '22222222-2222-4222-8222-222222222222', 'test', 'once', max(id) from event;
select throws_ok($$insert into alert (user_id, type, dedupe_key, event_id)
  select '22222222-2222-4222-8222-222222222222', 'test', 'once', max(id) from event$$,
  '23505', null, 'one alert per event, user and key');

-- Link codes --------------------------------------------------------------------------------------

select private.create_telegram_link_code('22222222-2222-4222-8222-222222222222',
  decode(repeat('01', 32), 'hex'), now() + interval '15 minutes');
select private.create_telegram_link_code('22222222-2222-4222-8222-222222222222',
  decode(repeat('02', 32), 'hex'), now() + interval '15 minutes');
select is((select count(*)::int from telegram_link_code), 1, 'a new code replaces the older one');
select is(private.consume_telegram_link_code(decode(repeat('01', 32), 'hex'), 7, null, null, now()),
  null, 'the replaced code is dead');
select is(private.consume_telegram_link_code(decode(repeat('02', 32), 'hex'), 7, 'fr', 'Fr', now()),
  '22222222-2222-4222-8222-222222222222'::uuid, 'a valid code returns its user');
select is((select chat_id from telegram_link
  where user_id = '22222222-2222-4222-8222-222222222222'), 7::bigint, 'and links the chat');
select is(private.consume_telegram_link_code(decode(repeat('02', 32), 'hex'), 8, null, null, now()),
  null, 'a code works once');

select private.create_telegram_link_code('11111111-1111-4111-8111-111111111111',
  decode(repeat('03', 32), 'hex'), now() + interval '15 minutes');
select is(private.consume_telegram_link_code(decode(repeat('03', 32), 'hex'), 9, null, null,
  now() + interval '16 minutes'), null, 'an expired code is refused');
select is(private.consume_telegram_link_code(decode(repeat('03', 32), 'hex'), 7, null, null, now()),
  '11111111-1111-4111-8111-111111111111'::uuid, 'another user links the same chat');
select is((select array_agg(user_id::text) from telegram_link),
  array['11111111-1111-4111-8111-111111111111'], 'and the chat moves to them');
select throws_ok($$insert into telegram_link (user_id, chat_id)
  values ('22222222-2222-4222-8222-222222222222', 7)$$, '23505', null, 'one user per chat');

set local role authenticated;
select throws_ok($$select private.create_telegram_link_code(
  '22222222-2222-4222-8222-222222222222', decode(repeat('04', 32), 'hex'), now())$$,
  '42501', null, 'the browser cannot create codes');
select throws_ok($$select private.consume_telegram_link_code(
  decode(repeat('04', 32), 'hex'), 1, null, null, now())$$,
  '42501', null, 'the browser cannot consume codes');
reset role;

select is((select count(*)::int from alert_cursor), 1, 'the cursor has one row');

-- Removing a member ------------------------------------------------------------------------------

insert into telegram_link (user_id, chat_id)
  values ('22222222-2222-4222-8222-222222222222', 11);
delete from auth.users where id = '22222222-2222-4222-8222-222222222222';
select is(
  (select count(*)::int from telegram_link where user_id = '22222222-2222-4222-8222-222222222222')
  + (select count(*)::int from telegram_link_code
     where user_id = '22222222-2222-4222-8222-222222222222')
  + (select count(*)::int from alert_gap_proximity
     where user_id = '22222222-2222-4222-8222-222222222222')
  + (select count(*)::int from alert where user_id = '22222222-2222-4222-8222-222222222222'),
  0, 'deleting the member deletes their chat link, codes, proximity rows and alerts');

select * from finish();
rollback;
