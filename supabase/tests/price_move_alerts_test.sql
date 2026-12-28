-- Messages about sudden moves: what the database itself guarantees (run with `supabase test db`).
begin;
create extension if not exists pgtap with schema extensions;
select plan(4);

insert into auth.users (id, instance_id, aud, role, email, encrypted_password) values
  ('b1111111-1111-4111-8111-111111111111', '00000000-0000-0000-0000-000000000000',
   'authenticated', 'authenticated', 'movealerts@example.com', 'hash');
insert into private.app_user (user_id, role, must_change_password, one_time_password_digest) values
  ('b1111111-1111-4111-8111-111111111111', 'trader', false, null);

create function pg_temp.told(kind text, key text) returns text language sql as $f$
  select format('insert into alert (user_id, type, dedupe_key, summary, message) values '
    '(%L, %L, %L, ''s'', ''m'')', 'b1111111-1111-4111-8111-111111111111', kind, key);
$f$;
select lives_ok(pg_temp.told('price_move', 'price_move:1'), 'a message about a move is stored');
select throws_ok(pg_temp.told('price_move', 'price_move:1'), '23505', null,
  'a member is told of a move once');
select lives_ok(pg_temp.told('price_move', 'price_move:2'), 'another move is another one');
select lives_ok(pg_temp.told('news', 'price_move:1'), 'and other types are not touched');

select * from finish();
rollback;
