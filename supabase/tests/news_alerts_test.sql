-- News alerts: what the database itself guarantees (run with `supabase test db`).
begin;
create extension if not exists pgtap with schema extensions;
select plan(4);

insert into auth.users (id, instance_id, aud, role, email, encrypted_password) values
  ('a1111111-1111-4111-8111-111111111111', '00000000-0000-0000-0000-000000000000',
   'authenticated', 'authenticated', 'newsalerts@example.com', 'hash');
insert into private.app_user (user_id, role, must_change_password, one_time_password_digest) values
  ('a1111111-1111-4111-8111-111111111111', 'trader', false, null);

create function pg_temp.told(kind text, key text) returns text language sql as $f$
  select format('insert into alert (user_id, type, dedupe_key, summary, message) values '
    '(%L, %L, %L, ''s'', ''m'')', 'a1111111-1111-4111-8111-111111111111', kind, key);
$f$;
select lives_ok(pg_temp.told('news', 'news:1'), 'a news alert is stored');
select throws_ok(pg_temp.told('news', 'news:1'), '23505', null, 'a member is told of a headline once');
select lives_ok(pg_temp.told('news', 'news:2'), 'another headline is another one');
-- Every alert type that came before is still accepted.
select lives_ok($$
  insert into alert (user_id, type, dedupe_key, summary, message)
  select 'a1111111-1111-4111-8111-111111111111', t, t, 's', 'm'
  from unnest(array[
    'new_plan', 'plan_entry_zone', 'scenario_invalidated', 'target_reached', 'gap_filled',
    'new_gap', 'gap_proximity', 'feed_stale', 'feed_recovered', 'test', 'daily_brief',
    'account_key', 'account_key_expiry', 'account_sync_failing', 'account_margin_mode',
    'position_no_stop', 'position_near_liquidation',
    'road_map_zone', 'road_map_stage_done', 'road_map_cancelled', 'trend_filter', 'release_heads_up'
  ]) as t
$$, 'every earlier alert type is still accepted');

select * from finish();
rollback;
