-- Copilot: what the database itself guarantees (run with `supabase test db`).
begin;
create extension if not exists pgtap with schema extensions;
select plan(22);

insert into auth.users (id, instance_id, aud, role, email, encrypted_password) values
  ('c1111111-1111-4111-8111-111111111111', '00000000-0000-0000-0000-000000000000',
   'authenticated', 'authenticated', 'copilot-a@example.com', 'hash'),
  ('c2222222-2222-4222-8222-222222222222', '00000000-0000-0000-0000-000000000000',
   'authenticated', 'authenticated', 'copilot-b@example.com', 'hash');
insert into private.app_user (user_id, role, must_change_password) values
  ('c1111111-1111-4111-8111-111111111111', 'trader', false),
  ('c2222222-2222-4222-8222-222222222222', 'trader', false);

insert into copilot_conversation (user_id, title) values
  ('c1111111-1111-4111-8111-111111111111', 'mine'),
  ('c2222222-2222-4222-8222-222222222222', 'theirs');
insert into copilot_message (conversation_id, user_id, role, content, status)
  select id, user_id, 'assistant', 'answer', 'answered' from copilot_conversation
  where user_id in ('c1111111-1111-4111-8111-111111111111',
    'c2222222-2222-4222-8222-222222222222');
insert into copilot_usage (user_id, day, messages) values
  ('c1111111-1111-4111-8111-111111111111', '2026-12-22', 1),
  ('c2222222-2222-4222-8222-222222222222', '2026-12-22', 1);

-- Access --------------------------------------------------------------------------------------

select ok(
  (select relrowsecurity from pg_class where oid = ('public.' || t)::regclass),
  t || ' has row level security')
  from unnest(array['copilot_conversation', 'copilot_message', 'copilot_usage']) as t;
select ok(not has_table_privilege(r, 'public.' || t, 'select'), r || ' cannot read ' || t)
  from unnest(array['anon', 'authenticated']) as r,
    unnest(array['copilot_conversation', 'copilot_message', 'copilot_usage']) as t;

set local role authenticated;
select set_config('request.jwt.claims',
  '{"sub": "c1111111-1111-4111-8111-111111111111", "role": "authenticated", "aal": "aal2"}',
  true);
select throws_ok('select * from copilot_message', '42501', null,
  'a browser cannot read messages, even its own');
reset role;

-- Checks --------------------------------------------------------------------------------------

select throws_ok($$
  insert into copilot_message (conversation_id, user_id, role, content)
  select id, 'c2222222-2222-4222-8222-222222222222', 'user', 'q' from copilot_conversation
  where user_id = 'c1111111-1111-4111-8111-111111111111'
$$, '23503', null, 'a message cannot sit in another user''s conversation');
select throws_ok($$
  insert into copilot_message (conversation_id, user_id, role, content, status)
  select id, user_id, 'user', 'q', 'answered' from copilot_conversation
  where user_id = 'c1111111-1111-4111-8111-111111111111'
$$, '23514', null, 'the user''s message has no status');
select throws_ok($$
  insert into copilot_message (conversation_id, user_id, role, content)
  select id, user_id, 'assistant', 'a' from copilot_conversation
  where user_id = 'c1111111-1111-4111-8111-111111111111'
$$, '23514', null, 'an answer has a status');
select throws_ok($$
  insert into copilot_usage (user_id, day, messages)
  values ('c1111111-1111-4111-8111-111111111111', '2026-12-23', -1)
$$, '23514', null, 'a count is never negative');
select throws_ok($$
  insert into copilot_conversation (user_id, title)
  values ('c1111111-1111-4111-8111-111111111111', repeat('x', 121))
$$, '23514', null, 'a title is at most 120 characters');

-- Question keys --------------------------------------------------------------------------------

select lives_ok($$
  insert into copilot_message (conversation_id, user_id, role, content, question_key)
  select id, user_id, 'user', 'q', 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa' from copilot_conversation
  where user_id = 'c1111111-1111-4111-8111-111111111111'
$$, 'a question can carry a key');
select throws_ok($$
  insert into copilot_message (conversation_id, user_id, role, content, question_key)
  select id, user_id, 'user', 'q', 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa' from copilot_conversation
  where user_id = 'c1111111-1111-4111-8111-111111111111'
$$, '23505', null, 'a member has one question per key');
select lives_ok($$
  insert into copilot_message (conversation_id, user_id, role, content, question_key)
  select id, user_id, 'user', 'q', 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa' from copilot_conversation
  where user_id = 'c2222222-2222-4222-8222-222222222222'
$$, 'two members can use the same key');
select lives_ok($$
  insert into copilot_message (conversation_id, user_id, role, content)
  select id, user_id, 'user', 'q' from copilot_conversation, generate_series(1, 2)
  where user_id = 'c1111111-1111-4111-8111-111111111111'
$$, 'questions without a key do not collide');
select throws_ok($$
  insert into copilot_message (conversation_id, user_id, role, content, status, question_key)
  select id, user_id, 'assistant', 'a', 'answered', gen_random_uuid() from copilot_conversation
  where user_id = 'c1111111-1111-4111-8111-111111111111'
$$, '23514', null, 'an answer has no key');

-- Cascade -------------------------------------------------------------------------------------

delete from auth.users where id = 'c1111111-1111-4111-8111-111111111111';
select is(
  (select count(*) from copilot_conversation
    where user_id = 'c1111111-1111-4111-8111-111111111111')
  + (select count(*) from copilot_message
    where user_id = 'c1111111-1111-4111-8111-111111111111')
  + (select count(*) from copilot_usage
    where user_id = 'c1111111-1111-4111-8111-111111111111'),
  0::bigint, 'removing a user removes their conversations, messages and usage');
select is(
  (select count(*) from copilot_conversation
    where user_id = 'c2222222-2222-4222-8222-222222222222')
  + (select count(*) from copilot_message
    where user_id = 'c2222222-2222-4222-8222-222222222222')
  + (select count(*) from copilot_usage
    where user_id = 'c2222222-2222-4222-8222-222222222222'),
  4::bigint, 'and leaves other users'' rows');

select * from finish();
rollback;
