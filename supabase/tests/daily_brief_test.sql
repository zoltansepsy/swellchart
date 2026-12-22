-- Daily brief: what the database itself guarantees (run with `supabase test db`).
begin;
create extension if not exists pgtap with schema extensions;
select plan(20);

insert into auth.users (id, instance_id, aud, role, email, encrypted_password) values
  ('d1111111-1111-4111-8111-111111111111', '00000000-0000-0000-0000-000000000000',
   'authenticated', 'authenticated', 'brief-a@example.com', 'hash'),
  ('d2222222-2222-4222-8222-222222222222', '00000000-0000-0000-0000-000000000000',
   'authenticated', 'authenticated', 'brief-b@example.com', 'hash');
insert into private.app_user (user_id, role, must_change_password) values
  ('d1111111-1111-4111-8111-111111111111', 'trader', false),
  ('d2222222-2222-4222-8222-222222222222', 'trader', false);
insert into instrument (symbol, venue, kind, tick_size) values ('BRIEF', 'test', 'spot', 0.01);
insert into daily_brief (user_id, last_due_at) values
  ('d1111111-1111-4111-8111-111111111111', '2026-12-22 07:00Z'),
  ('d2222222-2222-4222-8222-222222222222', '2026-12-22 07:00Z');

-- Access --------------------------------------------------------------------------------------

select ok(
  (select relrowsecurity from pg_class where oid = ('public.' || t)::regclass),
  t || ' has row level security')
  from unnest(array['daily_brief', 'brief_section']) as t;
select ok(not has_table_privilege(r, 'public.' || t, p), r || ' cannot ' || p || ' ' || t)
  from unnest(array['anon', 'authenticated']) as r,
    unnest(array['daily_brief', 'brief_section']) as t,
    unnest(array['select', 'insert']) as p;
select policies_are('public', 'daily_brief', array['own rows']);
select policies_are('public', 'brief_section', array[]::text[]);

set local role authenticated;
select set_config('request.jwt.claims',
  '{"sub": "d1111111-1111-4111-8111-111111111111", "role": "authenticated", "aal": "aal2"}',
  true);
select throws_ok('select * from daily_brief', '42501', null,
  'a browser cannot read daily_brief, even its own row');
reset role;

-- Checks --------------------------------------------------------------------------------------

select lives_ok($$
  insert into alert (user_id, type, dedupe_key, summary, message, deliver_after)
  values ('d1111111-1111-4111-8111-111111111111', 'daily_brief', 'brief:x', 's', 'm', now())
$$, 'daily_brief is an alert type');
select throws_ok($$
  insert into alert (user_id, type, dedupe_key, summary, message, deliver_after)
  values ('d1111111-1111-4111-8111-111111111111', 'nope', 'brief:y', 's', 'm', now())
$$, '23514', null, 'an unknown alert type is refused');
select throws_ok($$
  insert into brief_section (instrument_id, bar_close, facts, lead_status)
  select id, now(), '{}', 'maybe' from instrument where symbol = 'BRIEF'
$$, '23514', null, 'an unknown lead status is refused');
select throws_ok($$
  insert into brief_section (instrument_id, bar_close, facts, lead_status)
  select id, now(), '{}', 'written' from instrument where symbol = 'BRIEF'
$$, '23514', null, 'a written lead has text');
select throws_ok($$
  insert into brief_section (instrument_id, bar_close, facts, lead_status, lead_text)
  select id, now(), '{}', 'failed', 'text' from instrument where symbol = 'BRIEF'
$$, '23514', null, 'only a written lead has text');
select lives_ok($$
  insert into brief_section (instrument_id, bar_close, facts, lead_status, lead_text)
  select id, now(), '{}', 'written', 'text' from instrument where symbol = 'BRIEF'
$$, 'a section with its opening');

-- Cascade -------------------------------------------------------------------------------------

delete from auth.users where id = 'd1111111-1111-4111-8111-111111111111';
select is(
  (select array_agg(user_id::text) from daily_brief
    where user_id in ('d1111111-1111-4111-8111-111111111111',
      'd2222222-2222-4222-8222-222222222222')),
  array['d2222222-2222-4222-8222-222222222222'],
  'removing a user removes only their row');

select * from finish();
rollback;
