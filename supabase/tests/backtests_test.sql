-- Backtests (#28): what the database itself guarantees (run with `supabase test db`).
begin;
create extension if not exists pgtap with schema extensions;
select plan(52);

insert into auth.users (id, instance_id, aud, role, email, encrypted_password) values
  ('11111111-1111-4111-8111-111111111111', '00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated', 'owner@example.com', 'h'),
  ('22222222-2222-4222-8222-222222222222', '00000000-0000-0000-0000-000000000000', 'authenticated', 'authenticated', 'friend@example.com', 'h');
insert into auth.sessions (id, user_id) values
  ('a1111111-1111-4111-8111-111111111111', '11111111-1111-4111-8111-111111111111'),
  ('a2222222-2222-4222-8222-222222222222', '22222222-2222-4222-8222-222222222222');
insert into private.app_user (user_id, role, must_change_password) values
  ('11111111-1111-4111-8111-111111111111', 'admin', false),
  ('22222222-2222-4222-8222-222222222222', 'trader', false);
insert into instrument (symbol, venue, kind, tick_size) values ('BTCUSDT', 'bybit', 'perp', 0.1)
  on conflict (symbol, venue, kind) do nothing;

select has_table('public', 'backtest_run', 'backtest_run exists');
select is((select relrowsecurity from pg_class where oid = 'public.backtest_run'::regclass), true, 'backtest_run has RLS');
select table_privs_are('public', 'backtest_run', 'anon', array[]::text[], 'anon has nothing on backtest_run');
select table_privs_are('public', 'backtest_run', 'authenticated', array[]::text[], 'members have nothing on backtest_run');
select is((select relrowsecurity from pg_class where oid = 'public.backtest_service'::regclass), true, 'backtest_service has RLS');
select table_privs_are('public', 'backtest_service', 'anon', array[]::text[], 'anon has nothing on backtest_service');
select table_privs_are('public', 'backtest_service', 'authenticated', array[]::text[], 'members have nothing on backtest_service');
select has_table('public', 'backtest_chunk', 'backtest_chunk exists');
select is((select relrowsecurity from pg_class where oid = 'public.backtest_chunk'::regclass), true, 'backtest_chunk has RLS');
select table_privs_are('public', 'backtest_chunk', 'anon', array[]::text[], 'anon has nothing on backtest_chunk');
select table_privs_are('public', 'backtest_chunk', 'authenticated', array[]::text[], 'members have nothing on backtest_chunk');
select has_table('public', 'backtest_trade', 'backtest_trade exists');
select is((select relrowsecurity from pg_class where oid = 'public.backtest_trade'::regclass), true, 'backtest_trade has RLS');
select table_privs_are('public', 'backtest_trade', 'anon', array[]::text[], 'anon has nothing on backtest_trade');
select table_privs_are('public', 'backtest_trade', 'authenticated', array[]::text[], 'members have nothing on backtest_trade');
select has_table('public', 'backtest_scenario', 'backtest_scenario exists');
select is((select relrowsecurity from pg_class where oid = 'public.backtest_scenario'::regclass), true, 'backtest_scenario has RLS');
select table_privs_are('public', 'backtest_scenario', 'anon', array[]::text[], 'anon has nothing on backtest_scenario');
select table_privs_are('public', 'backtest_scenario', 'authenticated', array[]::text[], 'members have nothing on backtest_scenario');
select throws_ok($q$insert into backtest_run (user_id, status, instrument_id, plan_instrument_id, range_start,
  range_end, equity_usd, analysis_settings, user_settings, engine_version, started_at, heartbeat_at,
  report, finished_at, error)
select '11111111-1111-4111-8111-111111111111', 'paused', i.id, i.id, '2024-01-01', '2024-06-01', 10000, '{}', '{}', 'test',
  null, null, null, null, null
from instrument i where i.key = 'BTCUSDT@bybit-perp'$q$, '23514', null, 'an unknown run status');
select throws_ok($q$insert into backtest_run (user_id, status, instrument_id, plan_instrument_id, range_start,
  range_end, equity_usd, analysis_settings, user_settings, engine_version, started_at, heartbeat_at,
  report, finished_at, error)
select '11111111-1111-4111-8111-111111111111', 'queued', i.id, i.id, '2024-01-01', '2024-01-01', 10000, '{}', '{}', 'test',
  null, null, null, null, null
from instrument i where i.key = 'BTCUSDT@bybit-perp'$q$, '23514', null, 'an empty range');
select throws_ok($q$insert into backtest_run (user_id, status, instrument_id, plan_instrument_id, range_start,
  range_end, equity_usd, analysis_settings, user_settings, engine_version, started_at, heartbeat_at,
  report, finished_at, error)
select '11111111-1111-4111-8111-111111111111', 'queued', i.id, i.id, '2024-01-01', '2024-06-01', 0, '{}', '{}', 'test',
  null, null, null, null, null
from instrument i where i.key = 'BTCUSDT@bybit-perp'$q$, '23514', null, 'equity must be positive');
select throws_ok($q$insert into backtest_run (user_id, status, instrument_id, plan_instrument_id, range_start,
  range_end, equity_usd, analysis_settings, user_settings, engine_version, started_at, heartbeat_at,
  report, finished_at, error)
select '11111111-1111-4111-8111-111111111111', 'running', i.id, i.id, '2024-01-01', '2024-06-01', 10000, '{}', '{}', 'test',
  now(), null, null, null, null
from instrument i where i.key = 'BTCUSDT@bybit-perp'$q$, '23514', null, 'running needs a heartbeat');
select throws_ok($q$insert into backtest_run (user_id, status, instrument_id, plan_instrument_id, range_start,
  range_end, equity_usd, analysis_settings, user_settings, engine_version, started_at, heartbeat_at,
  report, finished_at, error)
select '11111111-1111-4111-8111-111111111111', 'succeeded', i.id, i.id, '2024-01-01', '2024-06-01', 10000, '{}', '{}', 'test',
  null, null, null, now(), null
from instrument i where i.key = 'BTCUSDT@bybit-perp'$q$, '23514', null, 'succeeded needs a report');
select lives_ok($q$insert into backtest_run (user_id, status, instrument_id, plan_instrument_id, range_start,
  range_end, equity_usd, analysis_settings, user_settings, engine_version, started_at, heartbeat_at,
  report, finished_at, error)
select '11111111-1111-4111-8111-111111111111', 'queued', i.id, i.id, '2024-01-01', '2024-06-01', 10000, '{}', '{}', 'test',
  null, null, null, null, null
from instrument i where i.key = 'BTCUSDT@bybit-perp'$q$, 'a queued run');
select throws_ok($q$insert into backtest_run (user_id, status, instrument_id, plan_instrument_id, range_start,
  range_end, equity_usd, analysis_settings, user_settings, engine_version, started_at, heartbeat_at,
  report, finished_at, error)
select '11111111-1111-4111-8111-111111111111', 'queued', i.id, i.id, '2024-01-01', '2024-06-01', 10000, '{}', '{}', 'test',
  null, null, null, null, null
from instrument i where i.key = 'BTCUSDT@bybit-perp'$q$, '23505', null, 'one queued or running run per user');
select lives_ok($q$insert into backtest_run (user_id, status, instrument_id, plan_instrument_id, range_start,
  range_end, equity_usd, analysis_settings, user_settings, engine_version, started_at, heartbeat_at,
  report, finished_at, error)
select '22222222-2222-4222-8222-222222222222', 'queued', i.id, i.id, '2024-01-01', '2024-06-01', 10000, '{}', '{}', 'test',
  null, null, null, null, null
from instrument i where i.key = 'BTCUSDT@bybit-perp'$q$, 'another member may queue a run');
select throws_ok($q$insert into backtest_chunk (run_id, user_id, year, record_start, record_end, progress)
select id, '22222222-2222-4222-8222-222222222222', 2024, '2024-01-01', '2024-06-01', 0 from backtest_run where user_id = '11111111-1111-4111-8111-111111111111'$q$, '23503', null, 'a chunk cannot point at another user''s run');
select throws_ok($q$insert into backtest_chunk (run_id, user_id, year, record_start, record_end, progress)
select id, '11111111-1111-4111-8111-111111111111', 2024, '2024-01-01', '2024-06-01', 1.5 from backtest_run where user_id = '11111111-1111-4111-8111-111111111111'$q$, '23514', null, 'progress is a share');
select lives_ok($q$insert into backtest_chunk (run_id, user_id, year, record_start, record_end, progress)
select id, '11111111-1111-4111-8111-111111111111', 2024, '2024-01-01', '2024-06-01', 0 from backtest_run where user_id = '11111111-1111-4111-8111-111111111111'$q$, 'a chunk');
select throws_ok($q$insert into backtest_trade (run_id, user_id, year, plan_id, scenario_id, tf, setup_type, side,
  entry_kind, counter_trend, confidence, proxy, made_at, window_end, entry, stop, target, rr_planned,
  qty, risk_usd, outcome, filled_at, exit_at, exit_price, r, pnl_usd)
select id, '11111111-1111-4111-8111-111111111111', 2024, 1, 's1', '1h', 'wave_3', 'long', 'limit', false, 0.5, false,
  '2024-01-01', '2024-03-01', 100, 110, 120, 2, 1, 10, 'target', '2024-02-01', '2024-02-02', 120, 2, 10
from backtest_run where user_id = '11111111-1111-4111-8111-111111111111'$q$, '23514', null, 'a long stops below its entry');
select throws_ok($q$insert into backtest_trade (run_id, user_id, year, plan_id, scenario_id, tf, setup_type, side,
  entry_kind, counter_trend, confidence, proxy, made_at, window_end, entry, stop, target, rr_planned,
  qty, risk_usd, outcome, filled_at, exit_at, exit_price, r, pnl_usd)
select id, '11111111-1111-4111-8111-111111111111', 2024, 1, 's1', '1h', 'wave_3', 'long', 'limit', false, 0.5, false,
  '2024-01-01', '2024-03-01', 100, 90, 120, 2, 1, 10, 'target', '2024-02-01', null, null, null, null
from backtest_run where user_id = '11111111-1111-4111-8111-111111111111'$q$, '23514', null, 'a target has an exit');
select throws_ok($q$insert into backtest_trade (run_id, user_id, year, plan_id, scenario_id, tf, setup_type, side,
  entry_kind, counter_trend, confidence, proxy, made_at, window_end, entry, stop, target, rr_planned,
  qty, risk_usd, outcome, filled_at, exit_at, exit_price, r, pnl_usd)
select id, '11111111-1111-4111-8111-111111111111', 2024, 1, 's1', '1h', 'wave_3', 'long', 'limit', false, 0.5, false,
  '2024-01-01', '2024-03-01', 100, 90, 120, 2, 1, 10, 'expired', '2024-02-01', null, null, null, null
from backtest_run where user_id = '11111111-1111-4111-8111-111111111111'$q$, '23514', null, 'an expired trade was never filled');
select throws_ok($q$insert into backtest_trade (run_id, user_id, year, plan_id, scenario_id, tf, setup_type, side,
  entry_kind, counter_trend, confidence, proxy, made_at, window_end, entry, stop, target, rr_planned,
  qty, risk_usd, outcome, filled_at, exit_at, exit_price, r, pnl_usd)
select id, '11111111-1111-4111-8111-111111111111', 2024, 1, 's1', '1h', 'wave_3', 'long', 'limit', false, 0.5, false,
  '2024-01-01', '2024-03-01', 100, 90, 120, 2, 1, 10, 'open', '2024-02-01', '2024-02-02', 120, 2, 10
from backtest_run where user_id = '11111111-1111-4111-8111-111111111111'$q$, '23514', null, 'an open trade has no exit');
select lives_ok($q$insert into backtest_trade (run_id, user_id, year, plan_id, scenario_id, tf, setup_type, side,
  entry_kind, counter_trend, confidence, proxy, made_at, window_end, entry, stop, target, rr_planned,
  qty, risk_usd, outcome, filled_at, exit_at, exit_price, r, pnl_usd)
select id, '11111111-1111-4111-8111-111111111111', 2024, 1, 's1', '1h', 'wave_3', 'long', 'limit', false, 0.5, false,
  '2024-01-01', '2024-03-01', 100, 90, 120, 2, 1, 10, 'target', '2024-02-01', '2024-02-02', 120, 2, 10
from backtest_run where user_id = '11111111-1111-4111-8111-111111111111'$q$, 'a closed trade');
select lives_ok($q$insert into backtest_trade (run_id, user_id, year, plan_id, scenario_id, tf, setup_type, side,
  entry_kind, counter_trend, confidence, proxy, made_at, window_end, entry, stop, target, rr_planned,
  qty, risk_usd, outcome, filled_at, exit_at, exit_price, r, pnl_usd)
select id, '11111111-1111-4111-8111-111111111111', 2024, 2, 's1', '1h', 'wave_3', 'long', 'limit', false, 0.5, false,
  '2024-01-01', '2024-03-01', 100, 90, 120, 2, 1, 10, 'open', '2024-02-01', null, null, null, null
from backtest_run where user_id = '11111111-1111-4111-8111-111111111111'$q$, 'an open trade');
select lives_ok($q$insert into backtest_trade (run_id, user_id, year, plan_id, scenario_id, tf, setup_type, side,
  entry_kind, counter_trend, confidence, proxy, made_at, window_end, entry, stop, target, rr_planned,
  qty, risk_usd, outcome)
select id, '11111111-1111-4111-8111-111111111111', 2024, 3, 's1', '1h', 'wave_3', 'long', 'limit', false, 0.5, false,
  '2024-01-01', '2024-03-01', 100, 90, 120, 2, 1, 10, 'unknown'
from backtest_run where user_id = '11111111-1111-4111-8111-111111111111'$q$, 'an unknown outcome was never filled');
select throws_ok($q$insert into backtest_scenario (run_id, user_id, year, scenario_id, tf, degree, pattern, direction,
  created_at, shown_at, confidence, best_rank, ended, ended_at, open)
select id, '11111111-1111-4111-8111-111111111111', 2024, 's2', '1h', 'Minor', 'impulse', 'up', '2024-01-02', '2024-01-02', 0.5, 1,
  'dropped', '2024-02-01', true from backtest_run where user_id = '11111111-1111-4111-8111-111111111111'$q$, '23514', null, 'an open count has not ended');
select lives_ok($q$insert into backtest_scenario (run_id, user_id, year, scenario_id, tf, degree, pattern, direction,
  created_at, shown_at, confidence, best_rank, ended, ended_at, open)
select id, '11111111-1111-4111-8111-111111111111', 2024, 's1', '1h', 'Minor', 'impulse', 'up', '2024-01-02', '2024-01-02', 0.5, 1,
  null, null, false from backtest_run where user_id = '11111111-1111-4111-8111-111111111111'$q$, 'a scenario outcome');
select throws_ok($q$insert into event (type, payload) values ('backtest', '{}')$q$, '23514', null, 'a backtest event needs a user');
select lives_ok($q$insert into event (type, payload, user_id) values
  ('backtest', '{"who": "owner"}', '11111111-1111-4111-8111-111111111111'), ('backtest', '{"who": "friend"}', '22222222-2222-4222-8222-222222222222')$q$, 'backtest events with users');

-- Realtime reads `event` as the browser's role ------------------------------------------------
set local role authenticated;

select set_config('request.jwt.claims', '{"sub": "11111111-1111-4111-8111-111111111111",
  "session_id": "a1111111-1111-4111-8111-111111111111", "role": "authenticated", "aal": "aal2"}', true);
select results_eq($$select payload ->> 'who' from event where type = 'backtest' order by id$$,
  array['owner'], 'the owner sees only their own backtest events');
select set_config('request.jwt.claims', '{"sub": "22222222-2222-4222-8222-222222222222",
  "session_id": "a2222222-2222-4222-8222-222222222222", "role": "authenticated", "aal": "aal2"}', true);
select results_eq($$select payload ->> 'who' from event where type = 'backtest' order by id$$,
  array['friend'], 'the friend sees only their own backtest events');
select throws_ok($q$select * from backtest_run$q$, '42501', null, 'members cannot read the tables');
reset role;

delete from auth.users where id = '11111111-1111-4111-8111-111111111111';
select is_empty($$select 1 from backtest_run where user_id = '11111111-1111-4111-8111-111111111111'$$, 'removing the user removes their backtest_run');
select is_empty($$select 1 from backtest_chunk where user_id = '11111111-1111-4111-8111-111111111111'$$, 'removing the user removes their backtest_chunk');
select is_empty($$select 1 from backtest_trade where user_id = '11111111-1111-4111-8111-111111111111'$$, 'removing the user removes their backtest_trade');
select is_empty($$select 1 from backtest_scenario where user_id = '11111111-1111-4111-8111-111111111111'$$, 'removing the user removes their backtest_scenario');
-- Cancellation, unknown outcomes and the engine of a finished year -----------------------------

select lives_ok($q$update backtest_run set status = 'cancelled', finished_at = now()
  where user_id = '22222222-2222-4222-8222-222222222222'$q$, 'a run can be cancelled');
select throws_ok($q$update backtest_run set finished_at = null
  where user_id = '22222222-2222-4222-8222-222222222222'$q$, '23514', null, 'a cancelled run has ended');
select lives_ok($q$insert into backtest_chunk (run_id, user_id, year, record_start, record_end)
select id, user_id, 2024, '2024-01-01', '2024-06-01' from backtest_run
where user_id = '22222222-2222-4222-8222-222222222222'$q$, 'a pending year');
select throws_ok($q$update backtest_chunk set status = 'succeeded', progress = 1, summary = '{}',
  finished_at = now() where user_id = '22222222-2222-4222-8222-222222222222'$q$, '23514', null,
  'a finished year records its engine');

select * from finish();
rollback;
