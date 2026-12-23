-- Trade planner: what the database itself guarantees (run with `supabase test db`).
begin;
create extension if not exists pgtap with schema extensions;
select plan(37);

insert into auth.users (id, instance_id, aud, role, email, encrypted_password) values
  ('a1111111-1111-4111-8111-111111111111', '00000000-0000-0000-0000-000000000000',
   'authenticated', 'authenticated', 'planner@example.com', 'hash');
insert into private.app_user (user_id, role, must_change_password, one_time_password_digest)
  values ('a1111111-1111-4111-8111-111111111111', 'trader', false, null);
insert into instrument (symbol, venue, kind, tick_size) values ('BTCUSDT', 'bybit', 'perp', 0.1)
  on conflict (symbol, venue, kind) do nothing;
insert into scenario (id, as_of, instrument_id, tf, degree, pattern, direction, position, labels,
  status, score, relative_confidence, invalidation, engine_version, settings_hash)
  select 's1', '2026-12-21', id, '1h', 'Minor', 'impulse', 'up', 'in wave 3', '[]', 'active', 1,
    0.5, '{}', 'test', 'test' from instrument where key = 'BTCUSDT@bybit-perp';

-- Columns -------------------------------------------------------------------------------------

select has_column('trade_plan', c, 'trade_plan has ' || c)
  from unnest(array['analysis_instrument_id', 'tf', 'as_of', 'entry_kind', 'entry_price', 'detail',
    'armed_at', 'status_changed_at', 'status_reason', 'entry_bar']) as c;
select col_not_null('trade_plan', c, c || ' is required')
  from unnest(array['analysis_instrument_id', 'tf', 'as_of', 'entry_kind', 'entry_price']) as c;

-- Access: unchanged ---------------------------------------------------------------------------

select ok(
  (select bool_and(relrowsecurity) from pg_class
    where oid in ('public.trade_plan'::regclass, 'public.journal'::regclass)),
  'row level security is still on for plans and the journal');
select is_empty(
  $$select 1 from information_schema.role_table_grants
    where table_schema = 'public' and table_name in ('trade_plan', 'journal')
      and grantee in ('anon', 'authenticated')$$,
  'browsers have no grants on plans or the journal');

-- trade_plan checks ---------------------------------------------------------------------------

select lives_ok($$
  insert into trade_plan (user_id, scenario_id, scenario_as_of, instrument_id,
    analysis_instrument_id, tf, as_of, side, setup_type, entry_kind, entry, entry_price, stop,
    targets, rr_tp1, qty, leverage, risk_usd)
  select 'a1111111-1111-4111-8111-111111111111', 's1', '2026-12-21', i.id, i.id, '1h',
    '2026-12-21 10:00+00', 'long', 'wave_3', 'stop', '{}', 100, 90, '[]', 2, 1, 1, 10
  from instrument i where i.key = 'BTCUSDT@bybit-perp'
$$, 'a valid long inserts');
select lives_ok($$
  insert into trade_plan (user_id, scenario_id, scenario_as_of, instrument_id,
    analysis_instrument_id, tf, as_of, side, setup_type, entry_kind, entry, entry_price, stop,
    targets, rr_tp1, qty, leverage, risk_usd)
  select 'a1111111-1111-4111-8111-111111111111', 's1', '2026-12-21', i.id, i.id, '1h',
    '2026-12-21 10:00+00', 'short', 'wave_5', 'limit', '{}', 100, 110, '[]', 2, 1, 1, 10
  from instrument i where i.key = 'BTCUSDT@bybit-perp'
$$, 'a valid short inserts');
select lives_ok($$
  insert into trade_plan (user_id, scenario_id, scenario_as_of, instrument_id,
    analysis_instrument_id, tf, as_of, side, setup_type, entry_kind, entry, entry_price, stop,
    targets, rr_tp1, qty, leverage, risk_usd)
  select 'a1111111-1111-4111-8111-111111111111', 's1', '2026-12-21', i.id, i.id, '1h',
    '2026-12-21 10:00+00', 'long', 'wave_3', 'limit', '{}', 100, 90, '[]', 2, 1, 1, 10
  from instrument i where i.key = 'BTCUSDT@bybit-perp'
$$, 'the same setup with the other entry kind inserts');
select throws_ok($$
  insert into trade_plan (user_id, scenario_id, scenario_as_of, instrument_id,
    analysis_instrument_id, tf, as_of, side, setup_type, entry_kind, entry, entry_price, stop,
    targets, rr_tp1, qty, leverage, risk_usd)
  select 'a1111111-1111-4111-8111-111111111111', 's1', '2026-12-21', i.id, i.id, '1h',
    '2026-12-21 10:00+00', 'long', 'wave_3', 'stop', '{}', 100, 90, '[]', 2, 1, 1, 10
  from instrument i where i.key = 'BTCUSDT@bybit-perp'
$$, '23505', null, 'one plan per user, scenario, setup and entry kind');
select throws_ok($$
  insert into trade_plan (user_id, scenario_id, scenario_as_of, instrument_id,
    analysis_instrument_id, tf, as_of, side, setup_type, entry_kind, entry, entry_price, stop,
    targets, rr_tp1, qty, leverage, risk_usd)
  select 'a1111111-1111-4111-8111-111111111111', 's1', '2026-12-21', i.id, i.id, '1h',
    '2026-12-21 10:00+00', 'long', 'wave_c', 'stop', '{}', 100, 100, '[]', 2, 1, 1, 10
  from instrument i where i.key = 'BTCUSDT@bybit-perp'
$$, '23514', null, 'a long''s stop must be below its entry');
select throws_ok($$
  insert into trade_plan (user_id, scenario_id, scenario_as_of, instrument_id,
    analysis_instrument_id, tf, as_of, side, setup_type, entry_kind, entry, entry_price, stop,
    targets, rr_tp1, qty, leverage, risk_usd)
  select 'a1111111-1111-4111-8111-111111111111', 's1', '2026-12-21', i.id, i.id, '1h',
    '2026-12-21 10:00+00', 'short', 'wave_c', 'stop', '{}', 100, 100, '[]', 2, 1, 1, 10
  from instrument i where i.key = 'BTCUSDT@bybit-perp'
$$, '23514', null, 'a short''s stop must be above its entry');
select throws_ok($$
  insert into trade_plan (user_id, scenario_id, scenario_as_of, instrument_id,
    analysis_instrument_id, tf, as_of, side, setup_type, entry_kind, entry, entry_price, stop,
    targets, rr_tp1, qty, leverage, risk_usd)
  select 'a1111111-1111-4111-8111-111111111111', 's1', '2026-12-21', i.id, i.id, '1h',
    '2026-12-21 10:00+00', 'long', 'wave_c', 'market', '{}', 100, 90, '[]', 2, 1, 1, 10
  from instrument i where i.key = 'BTCUSDT@bybit-perp'
$$, '23514', null, 'an entry kind is limit or stop');
select throws_ok($$
  insert into trade_plan (user_id, scenario_id, scenario_as_of, instrument_id,
    analysis_instrument_id, tf, as_of, side, setup_type, entry_kind, entry, entry_price, stop,
    targets, rr_tp1, qty, leverage, risk_usd)
  select 'a1111111-1111-4111-8111-111111111111', 's1', '2026-12-21', i.id, i.id, '2h',
    '2026-12-21 10:00+00', 'long', 'wave_c', 'stop', '{}', 100, 90, '[]', 2, 1, 1, 10
  from instrument i where i.key = 'BTCUSDT@bybit-perp'
$$, '23514', null, 'a timeframe is one of the analysed ones');
select throws_ok($$
  insert into trade_plan (user_id, scenario_id, scenario_as_of, instrument_id,
    analysis_instrument_id, tf, as_of, side, setup_type, entry_kind, entry, entry_price, stop,
    targets, rr_tp1, qty, leverage, risk_usd, status)
  select 'a1111111-1111-4111-8111-111111111111', 's1', '2026-12-21', i.id, i.id, '1h',
    '2026-12-21 10:00+00', 'long', 'wave_c', 'stop', '{}', 100, 90, '[]', 2, 1, 1, 10, 'armed'
  from instrument i where i.key = 'BTCUSDT@bybit-perp'
$$, '23514', null, 'an armed plan has an armed_at');
select throws_ok($$
  insert into trade_plan (user_id, scenario_id, scenario_as_of, instrument_id,
    analysis_instrument_id, tf, as_of, side, setup_type, entry_kind, entry, entry_price, stop,
    targets, rr_tp1, qty, leverage, risk_usd, expires_at)
  select 'a1111111-1111-4111-8111-111111111111', 's1', '2026-12-21', i.id, i.id, '1h',
    '2026-12-21 10:00+00', 'long', 'wave_c', 'stop', '{}', 100, 90, '[]', 2, 1, 1, 10,
    '2026-12-21 10:00+00'
  from instrument i where i.key = 'BTCUSDT@bybit-perp'
$$, '23514', null, 'a plan expires after its as_of');
select throws_ok($$
  insert into trade_plan (user_id, scenario_id, scenario_as_of, instrument_id,
    analysis_instrument_id, tf, as_of, side, setup_type, entry_kind, entry, entry_price, stop,
    targets, rr_tp1, qty, leverage, risk_usd)
  select 'a1111111-1111-4111-8111-111111111111', 's1', '2026-12-21', i.id, i.id, '1h',
    '2026-12-21 10:00+00', 'long', 'wave_c', 'stop', '{}', 100, 90, '[]', 0, 1, 1, 10
  from instrument i where i.key = 'BTCUSDT@bybit-perp'
$$, '23514', null, 'the reward-to-risk is positive');

-- entry_bar: the bar a moving entry keeps once the plan is no longer proposed.
select col_is_null('trade_plan', 'entry_bar', 'entry_bar is optional');
select throws_ok($$
  update trade_plan set entry_bar = as_of where setup_type = 'wave_5' and status = 'proposed'
$$, '23514', null, 'a proposed plan keeps no bar');
select throws_ok($$
  update trade_plan set status = 'dismissed', entry_bar = as_of - interval '1 hour'
  where setup_type = 'wave_5'
$$, '23514', null, 'the kept bar is not before the plan''s as_of');
select lives_ok($$
  update trade_plan set status = 'dismissed', entry_bar = as_of where setup_type = 'wave_5'
$$, 'a plan that left proposed keeps its bar');

-- journal checks ------------------------------------------------------------------------------

select lives_ok($$
  insert into journal (user_id, trade_plan_id, taken, fill_price, notes)
  select user_id, id, true, 100, repeat('x', 2000) from trade_plan
  where setup_type = 'wave_3' and entry_kind = 'stop'
$$, 'a valid journal entry inserts');
select throws_ok($$
  insert into journal (user_id, trade_plan_id, taken, fill_price)
  select user_id, id, true, 0 from trade_plan where setup_type = 'wave_3' and entry_kind = 'stop'
$$, '23514', null, 'a fill price is positive');
select throws_ok($$
  insert into journal (user_id, trade_plan_id, taken, exit_price)
  select user_id, id, true, -1 from trade_plan where setup_type = 'wave_3' and entry_kind = 'stop'
$$, '23514', null, 'an exit price is positive');
select throws_ok($$
  insert into journal (user_id, trade_plan_id, taken, fill_price)
  select user_id, id, false, 100 from trade_plan
  where setup_type = 'wave_3' and entry_kind = 'stop'
$$, '23514', null, 'prices need a plan that was taken');
select throws_ok($$
  insert into journal (user_id, trade_plan_id, taken, notes)
  select user_id, id, false, repeat('x', 2001) from trade_plan
  where setup_type = 'wave_3' and entry_kind = 'stop'
$$, '23514', null, 'notes are at most 2,000 characters');

select * from finish();
rollback;
