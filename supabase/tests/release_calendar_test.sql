-- The release calendar: what the database itself guarantees (run with `supabase test db`).
begin;
create extension if not exists pgtap with schema extensions;
select plan(15);

insert into auth.users (id, instance_id, aud, role, email, encrypted_password) values
  ('a1111111-1111-4111-8111-111111111111', '00000000-0000-0000-0000-000000000000',
   'authenticated', 'authenticated', 'releases@example.com', 'hash');
insert into private.app_user (user_id, role, must_change_password, one_time_password_digest) values
  ('a1111111-1111-4111-8111-111111111111', 'trader', false, null);

-- Access --------------------------------------------------------------------------------------

select ok(
  (select bool_and(relrowsecurity) from pg_class
    where oid in ('public.release_event'::regclass, 'public.release_source'::regclass)),
  'row level security is on for the release calendar');
select is_empty(
  $$select 1 from information_schema.role_table_grants
    where table_schema = 'public' and table_name in ('release_event', 'release_source')
      and grantee in ('anon', 'authenticated')$$,
  'browsers have no grants on the release calendar');

-- release_event -------------------------------------------------------------------------------

select lives_ok($$insert into release_event values ('cpi', '2027-01-13T13:30:00Z')$$, 'a release inserts');
select throws_ok($$insert into release_event values ('cpi', '2027-01-13T13:30:00Z')$$, '23505', null,
  'the same release is stored once');
select throws_ok($$insert into release_event values ('gdp', now())$$, '23514', null, 'an unknown event is refused');
select throws_ok($$insert into release_event values ('cpi', 'infinity')$$, '23514', null,
  'an endless time is refused');

-- release_source ------------------------------------------------------------------------------

select lives_ok($$insert into release_source values ('cpi', now(), now(), null)$$, 'a read page is stored');
select lives_ok($$insert into release_source values ('jobs_report', now(), null, 'refused')$$,
  'a page never read says why');
select throws_ok($$insert into release_source values ('fomc_statement', now(), null, null)$$, '23514', null,
  'a source needs a read time or an error');
select throws_ok($$insert into release_source values ('fomc_statement', now(), now(), 'broken')$$, '23514', null,
  'an unknown error is refused');
select throws_ok($$insert into release_source values ('gdp', now(), now(), null)$$, '23514', null,
  'an unknown source is refused');

-- Alerts --------------------------------------------------------------------------------------

create function pg_temp.told(kind text, key text) returns text language sql as $f$
  select format('insert into alert (user_id, type, dedupe_key, summary, message) values '
    '(%L, %L, %L, ''s'', ''m'')', 'a1111111-1111-4111-8111-111111111111', kind, key);
$f$;
select lives_ok(pg_temp.told('release_heads_up', 'release:cpi:1'), 'a heads-up is stored');
select throws_ok(pg_temp.told('release_heads_up', 'release:cpi:1'), '23505', null,
  'a member is told of a release once');
select lives_ok(pg_temp.told('release_heads_up', 'release:cpi:2'), 'another release is another one');
-- Every alert type that came before is still accepted.
select lives_ok($$
  insert into alert (user_id, type, dedupe_key, summary, message)
  select 'a1111111-1111-4111-8111-111111111111', t, t, 's', 'm'
  from unnest(array[
    'new_plan', 'plan_entry_zone', 'scenario_invalidated', 'target_reached', 'gap_filled',
    'new_gap', 'gap_proximity', 'feed_stale', 'feed_recovered', 'test', 'daily_brief',
    'account_key', 'account_key_expiry', 'account_sync_failing', 'account_margin_mode',
    'position_no_stop', 'position_near_liquidation',
    'road_map_zone', 'road_map_stage_done', 'road_map_cancelled'
  ]) as t
$$, 'every earlier alert type is still accepted');

select * from finish();
rollback;
