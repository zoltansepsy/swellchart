-- Calibration (#29): what the database itself guarantees (run with `supabase test db`).
begin;
create extension if not exists pgtap with schema extensions;
select plan(44);

insert into auth.users (id, instance_id, aud, role, email, encrypted_password) values
  ('11111111-1111-4111-8111-111111111111', '00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated', 'owner@example.com', 'h'),
  ('22222222-2222-4222-8222-222222222222', '00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated', 'friend@example.com', 'h');
insert into private.app_user (user_id, role, must_change_password) values
  ('11111111-1111-4111-8111-111111111111', 'admin', false),
  ('22222222-2222-4222-8222-222222222222', 'trader', false);
insert into instrument (symbol, venue, kind, tick_size) values ('BTCUSDT', 'bybit', 'perp', 0.1)
  on conflict (symbol, venue, kind) do nothing;

insert into backtest_run (user_id, instrument_id, plan_instrument_id, range_start, range_end,
  equity_usd, analysis_settings, user_settings, engine_version)
select u, i.id, i.id, '2024-01-01', '2024-06-01', 10000, '{}', '{}', 'test'
from instrument i, unnest(array['11111111-1111-4111-8111-111111111111',
  '22222222-2222-4222-8222-222222222222']::uuid[]) as u
where i.key = 'BTCUSDT@bybit-perp';
insert into backtest_chunk (run_id, user_id, year, record_start, record_end)
select id, user_id, 2024, '2024-01-01', '2024-06-01' from backtest_run;

select has_table('public', 'backtest_features', 'backtest_features exists');
select is((select relrowsecurity from pg_class where oid = 'public.backtest_features'::regclass), true, 'backtest_features has RLS');
select table_privs_are('public', 'backtest_features', 'anon', array[]::text[], 'anon has nothing on backtest_features');
select table_privs_are('public', 'backtest_features', 'authenticated', array[]::text[], 'members have nothing on backtest_features');
select has_table('public', 'calibration_fit', 'calibration_fit exists');
select is((select relrowsecurity from pg_class where oid = 'public.calibration_fit'::regclass), true, 'calibration_fit has RLS');
select table_privs_are('public', 'calibration_fit', 'anon', array[]::text[], 'anon has nothing on calibration_fit');
select table_privs_are('public', 'calibration_fit', 'authenticated', array[]::text[], 'members have nothing on calibration_fit');
select has_table('public', 'calibration', 'calibration exists');
select is((select relrowsecurity from pg_class where oid = 'public.calibration'::regclass), true, 'calibration has RLS');
select table_privs_are('public', 'calibration', 'anon', array[]::text[], 'anon has nothing on calibration');
select table_privs_are('public', 'calibration', 'authenticated', array[]::text[], 'members have nothing on calibration');
select has_column('public', 'backtest_scenario', 'open_target', 'scenarios say whether a target was open');
select lives_ok($q$insert into backtest_scenario (run_id, user_id, year, scenario_id, tf, degree, pattern, direction, created_at, shown_at, confidence, best_rank, open) values ((select id from backtest_run where user_id = '11111111-1111-4111-8111-111111111111'), '11111111-1111-4111-8111-111111111111', 2024, 'a', '1h', 'Minor', 'impulse', 'up', '2024-02-01', '2024-02-01', 0.4, 1, false)$q$, 'a count recorded without a resolution');
select lives_ok($q$insert into backtest_scenario (run_id, user_id, year, scenario_id, tf, degree, pattern, direction, created_at, shown_at, confidence, best_rank, open, resolution, resolved_at, resolved_away) values ((select id from backtest_run where user_id = '11111111-1111-4111-8111-111111111111'), '11111111-1111-4111-8111-111111111111', 2024, 'b', '1h', 'Minor', 'impulse', 'up', '2024-02-01', '2024-02-01', 0.4, 1, false, 'target', '2024-02-02', true)$q$, 'a count price decided');
select lives_ok($q$insert into backtest_scenario (run_id, user_id, year, scenario_id, tf, degree, pattern, direction, created_at, shown_at, confidence, best_rank, open, resolution, resolved_at, resolved_away) values ((select id from backtest_run where user_id = '11111111-1111-4111-8111-111111111111'), '11111111-1111-4111-8111-111111111111', 2024, 'c', '1h', 'Minor', 'impulse', 'up', '2024-02-01', '2024-02-01', 0.4, 1, false, 'unresolved', null, null)$q$, 'a count price never decided');
select throws_ok($q$insert into backtest_scenario (run_id, user_id, year, scenario_id, tf, degree, pattern, direction, created_at, shown_at, confidence, best_rank, open, resolution, resolved_at, resolved_away) values ((select id from backtest_run where user_id = '11111111-1111-4111-8111-111111111111'), '11111111-1111-4111-8111-111111111111', 2024, 'd', '1h', 'Minor', 'impulse', 'up', '2024-02-01', '2024-02-01', 0.4, 1, false, 'broken', null, null)$q$, '23514', null, 'a decided count says when');
select throws_ok($q$insert into backtest_scenario (run_id, user_id, year, scenario_id, tf, degree, pattern, direction, created_at, shown_at, confidence, best_rank, open, resolution, resolved_at, resolved_away) values ((select id from backtest_run where user_id = '11111111-1111-4111-8111-111111111111'), '11111111-1111-4111-8111-111111111111', 2024, 'e', '1h', 'Minor', 'impulse', 'up', '2024-02-01', '2024-02-01', 0.4, 1, false, 'unresolved', '2024-02-02', false)$q$, '23514', null, 'an undecided count has no time');
select throws_ok($q$insert into backtest_scenario (run_id, user_id, year, scenario_id, tf, degree, pattern, direction, created_at, shown_at, confidence, best_rank, open, resolution, resolved_at, resolved_away) values ((select id from backtest_run where user_id = '11111111-1111-4111-8111-111111111111'), '11111111-1111-4111-8111-111111111111', 2024, 'f', '1h', 'Minor', 'impulse', 'up', '2024-02-01', '2024-02-01', 0.4, 1, false, 'expired', null, null)$q$, '23514', null, 'an unknown resolution');
select throws_ok($q$insert into backtest_features (run_id, user_id, year, object_path, sha256, byte_size, set_count, row_count) values ((select id from backtest_run where user_id = '11111111-1111-4111-8111-111111111111'), '22222222-2222-4222-8222-222222222222', 2024, 'runs/x', repeat('a', 64), 10, 1, 1)$q$, '23503', null, 'features cannot point at another user''s run');
select throws_ok($q$insert into backtest_features (run_id, user_id, year, object_path, sha256, byte_size, set_count, row_count) values ((select id from backtest_run where user_id = '11111111-1111-4111-8111-111111111111'), '11111111-1111-4111-8111-111111111111', 2024, 'runs/x', 'nope', 10, 1, 1)$q$, '23514', null, 'a features row needs a sha256');
select throws_ok($q$insert into backtest_features (run_id, user_id, year, object_path, sha256, byte_size, set_count, row_count) values ((select id from backtest_run where user_id = '11111111-1111-4111-8111-111111111111'), '11111111-1111-4111-8111-111111111111', 2024, 'runs/x', repeat('a', 64), 10, 2, 1)$q$, '23514', null, 'fewer rows than sets');
select throws_ok($q$insert into backtest_features (run_id, user_id, year, object_path, sha256, byte_size, set_count, row_count) values ((select id from backtest_run where user_id = '11111111-1111-4111-8111-111111111111'), '11111111-1111-4111-8111-111111111111', 2023, 'runs/x', repeat('a', 64), 10, 1, 1)$q$, '23503', null, 'features need their chunk');
select lives_ok($q$insert into backtest_features (run_id, user_id, year, object_path, sha256, byte_size, set_count, row_count) values ((select id from backtest_run where user_id = '11111111-1111-4111-8111-111111111111'), '11111111-1111-4111-8111-111111111111', 2024, 'runs/x', repeat('a', 64), 10, 1, 1)$q$, 'a features row');
select throws_ok($q$insert into calibration_fit (user_id, run_id, tune, engine_version, settings_hash) values ('22222222-2222-4222-8222-222222222222', (select id from backtest_run where user_id = '11111111-1111-4111-8111-111111111111'), true, '1', 'h')$q$, '23503', null, 'a fit cannot point at another user''s run');
select throws_ok($q$insert into calibration_fit (user_id, run_id, tune, engine_version, settings_hash, status) values ('11111111-1111-4111-8111-111111111111', (select id from backtest_run where user_id = '11111111-1111-4111-8111-111111111111'), true, '1', 'h', 'paused')$q$, '23514', null, 'an unknown fit status');
select throws_ok($q$insert into calibration_fit (user_id, run_id, tune, engine_version, settings_hash, status) values ('11111111-1111-4111-8111-111111111111', (select id from backtest_run where user_id = '11111111-1111-4111-8111-111111111111'), true, '1', 'h', 'running')$q$, '23514', null, 'running needs a start');
select throws_ok($q$insert into calibration_fit (user_id, run_id, tune, engine_version, settings_hash, status, finished_at) values ('11111111-1111-4111-8111-111111111111', (select id from backtest_run where user_id = '11111111-1111-4111-8111-111111111111'), true, '1', 'h', 'succeeded', now())$q$, '23514', null, 'succeeded needs a report');
select throws_ok($q$insert into calibration_fit (user_id, run_id, tune, engine_version, settings_hash, status, finished_at) values ('11111111-1111-4111-8111-111111111111', (select id from backtest_run where user_id = '11111111-1111-4111-8111-111111111111'), true, '1', 'h', 'failed', now())$q$, '23514', null, 'failed needs an error');
select lives_ok($q$insert into calibration_fit (user_id, run_id, tune, engine_version, settings_hash) values ('11111111-1111-4111-8111-111111111111', (select id from backtest_run where user_id = '11111111-1111-4111-8111-111111111111'), true, '1', 'h')$q$, 'a queued fit');
select throws_ok($q$insert into calibration_fit (user_id, run_id, tune, engine_version, settings_hash) values ('11111111-1111-4111-8111-111111111111', (select id from backtest_run where user_id = '11111111-1111-4111-8111-111111111111'), true, '1', 'h')$q$, '23505', null, 'one active fit per user');
select lives_ok($q$insert into calibration_fit (user_id, run_id, tune, engine_version, settings_hash) values ('22222222-2222-4222-8222-222222222222', (select id from backtest_run where user_id = '22222222-2222-4222-8222-222222222222'), true, '1', 'h')$q$, 'another user has their own queue');
select throws_ok($q$insert into calibration (kind, weights_before, weights_after, applied_by, applied_by_name, curves, method, engine_version, settings_hash, fitted_on) values ('tried', '{}', '{}', '11111111-1111-4111-8111-111111111111', 'Owner', '[]', 'replayed', '1', 'h', '{}')$q$, '23514', null, 'an unknown kind');
select throws_ok($q$insert into calibration (kind, weights_before, weights_after, applied_by, applied_by_name, curves, method, engine_version, settings_hash, fitted_on) values ('applied', '{}', '{}', '11111111-1111-4111-8111-111111111111', 'Owner', '[]', 'guessed', '1', 'h', '{}')$q$, '23514', null, 'an unknown method');
select throws_ok($q$insert into calibration (kind, weights_before, weights_after, applied_by, applied_by_name) values ('applied', '{}', '{}', '11111111-1111-4111-8111-111111111111', 'Owner')$q$, '23514', null, 'applied needs curves');
select throws_ok($q$insert into calibration (kind, weights_before, weights_after, applied_by, applied_by_name, curves, method) values ('applied', '{}', '{}', '11111111-1111-4111-8111-111111111111', 'Owner', '[]', 'replayed')$q$, '23514', null, 'the five fields are null together');
select throws_ok($q$insert into calibration (kind, weights_before, weights_after, applied_by, applied_by_name) values ('reverted', '{}', '{}', '11111111-1111-4111-8111-111111111111', 'Owner')$q$, '23514', null, 'reverted needs undoes_id');
select lives_ok($q$insert into calibration (kind, weights_before, weights_after, applied_by, applied_by_name, curves, method, engine_version, settings_hash, fitted_on) values ('applied', '{}', '{}', '11111111-1111-4111-8111-111111111111', 'Owner', '[]', 'replayed', '1', 'h', '{}')$q$, 'an applied calibration');
select throws_ok($q$insert into calibration (kind, weights_before, weights_after, applied_by, applied_by_name, curves, method, engine_version, settings_hash, fitted_on, undoes_id) values ('applied', '{}', '{}', '11111111-1111-4111-8111-111111111111', 'Owner', '[]', 'replayed', '1', 'h', '{}', (select max(id) from calibration))$q$, '23514', null, 'only a revert undoes');
select lives_ok($q$insert into calibration (kind, weights_before, weights_after, applied_by, applied_by_name, undoes_id) values ('reverted', '{}', '{}', '11111111-1111-4111-8111-111111111111', 'Owner', (select max(id) from calibration))$q$, 'a revert to none');
delete from auth.users where id = '11111111-1111-4111-8111-111111111111';
select is((select count(*)::int from calibration), 2, 'removing the member keeps the history');
select is((select count(*)::int from calibration where applied_by is null and applied_by_name = 'Owner'), 2, 'with their name');
select is((select count(*)::int from calibration_fit where user_id = '11111111-1111-4111-8111-111111111111'), 0, 'their fits go');
select is((select count(*)::int from backtest_features where user_id = '11111111-1111-4111-8111-111111111111'), 0, 'and their features rows');

select * from finish();
rollback;
