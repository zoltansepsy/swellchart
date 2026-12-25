-- Trend filter: what the database itself guarantees (run with `supabase test db`).
begin;
create extension if not exists pgtap with schema extensions;
select plan(14);

insert into auth.users (id, instance_id, aud, role, email, encrypted_password) values
  ('a1111111-1111-4111-8111-111111111111', '00000000-0000-0000-0000-000000000000',
   'authenticated', 'authenticated', 'trend@example.com', 'hash');
insert into private.app_user (user_id, role, must_change_password) values
  ('a1111111-1111-4111-8111-111111111111', 'trader', false);
insert into instrument (symbol, venue, kind, tick_size) values ('TRTEST', 'test', 'spot', 0.01);

select ok(
  (select relrowsecurity from pg_class where oid = 'public.trend_filter_day'::regclass),
  'row level security is on');
select is_empty(
  $$select 1 from information_schema.role_table_grants
    where table_schema = 'public' and table_name = 'trend_filter_day'
      and grantee in ('anon', 'authenticated')$$,
  'browsers have no grants');

-- One row with the given values, for the test instrument.
create function pg_temp.row(day date, votes int, score float8, wanted float8, size_limit float8,
  close float8 default 100)
returns text language sql as $f$
  select format(
    'insert into trend_filter_day (instrument_id, day, close, votes_up, score, volatility, '
    'wanted, size_limit) select id, %L, %L, %s, %L, 0.5, %L, %L from instrument '
    'where symbol = %L', day, close, votes, score, wanted, size_limit, 'TRTEST')
$f$;

select lives_ok(pg_temp.row('2026-01-01', 4, 1, 0.6, 0.6), 'a valid row inserts');
select lives_ok(pg_temp.row('2026-01-02', 2, 0, 0, 0), 'a flat row inserts');
select throws_ok(pg_temp.row('2026-01-03', 4, 1.1, 0.6, 0.6), '23514', null, 'a score above 1');
select throws_ok(pg_temp.row('2026-01-03', 4, 1, 0.6, 'NaN'), '23514', null, 'a NaN limit');
select throws_ok(pg_temp.row('2026-01-03', 5, 1, 0.6, 0.6), '23514', null, 'five votes');
select throws_ok(pg_temp.row('2026-01-03', 4, 1, 0, 0.6), '23514', null,
  'a limit while none is wanted');
select throws_ok(pg_temp.row('2026-01-03', 2, 0, 0.6, 0.6), '23514', null,
  'a size without a score');
select throws_ok(pg_temp.row('2026-01-03', 4, 1, 0.6, 0.6, 'Infinity'), '23514', null,
  'an infinite close');
select throws_ok(pg_temp.row('2026-01-01', 4, 1, 0.6, 0.6), '23505', null, 'a day twice');

select lives_ok(
  $$insert into event (type, ref_id, payload) values ('trend_filter', 'BTCUSD@bitstamp-spot', '{}')$$,
  'the event has no user');
select lives_ok(
  $$insert into alert (user_id, type, dedupe_key)
    values ('a1111111-1111-4111-8111-111111111111', 'trend_filter', 'trend_filter:2026-01-01')$$,
  'the alert type is accepted');

set local role authenticated;
select throws_ok($$select * from trend_filter_day$$, '42501', null,
  'the browser cannot read the table');
reset role;

select * from finish();
rollback;
