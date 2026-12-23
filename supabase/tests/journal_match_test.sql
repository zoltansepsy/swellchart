-- Journal matching (M9·2, #36): what the database itself guarantees (run with `supabase test db`).
begin;
create extension if not exists pgtap with schema extensions;
select plan(31);

insert into auth.users (id, instance_id, aud, role, email) values
  ('c1111111-1111-4111-8111-111111111111', '00000000-0000-0000-0000-000000000000',
   'authenticated', 'authenticated', 'match-a@example.com'),
  ('c2222222-2222-4222-8222-222222222222', '00000000-0000-0000-0000-000000000000',
   'authenticated', 'authenticated', 'match-b@example.com');
insert into private.app_user (user_id, role, must_change_password) values
  ('c1111111-1111-4111-8111-111111111111', 'trader', false),
  ('c2222222-2222-4222-8222-222222222222', 'trader', false);
insert into instrument (symbol, venue, kind, tick_size) values ('MATCHTEST', 'test', 'perp', 0.1);
insert into scenario (id, as_of, instrument_id, tf, degree, pattern, direction, position, labels,
  status, score, relative_confidence, invalidation, engine_version, settings_hash)
  select 'match-s1', '2026-12-21', id, '1d', 'Minor', 'impulse', 'up', 'in wave 3', '[]', 'active', 1,
    0.5, '{}', 'test', 'test' from instrument where key = 'MATCHTEST@test-perp';
insert into trade_plan (user_id, scenario_id, scenario_as_of, instrument_id,
  analysis_instrument_id, tf, as_of, side, setup_type, entry_kind, entry, entry_price, stop,
  targets, rr_tp1, qty, leverage, risk_usd)
  select u, 'match-s1', '2026-12-21', i.id, i.id, '1d', '2026-12-21', 'long', 'wave_3', 'stop', '{}',
    100, 90, '[]', 2, 1, 1, 10
  from instrument i, unnest(array['c1111111-1111-4111-8111-111111111111',
    'c2222222-2222-4222-8222-222222222222']::uuid[]) as u
  where i.key = 'MATCHTEST@test-perp';

insert into exchange_account (user_id, sealed_key, seal_key_id) values
  ('c1111111-1111-4111-8111-111111111111', decode(repeat('ab', 60), 'hex'), 'k'),
  ('c2222222-2222-4222-8222-222222222222', decode(repeat('cd', 60), 'hex'), 'k');
insert into account_snapshot (account_id, ts, read_at, equity_usd, coins)
  select id, '2026-12-23 10:00Z', now(), 1, '{}' from exchange_account
  where user_id in ('c1111111-1111-4111-8111-111111111111',
    'c2222222-2222-4222-8222-222222222222');
insert into position (account_id, symbol, position_idx, ts, side, qty, entry_price, settle_coin,
  auto_add_margin)
  select id, 'BTCUSDT', 0, now(), 'long', 1, 100, 'USDT', false from exchange_account
  where user_id in ('c1111111-1111-4111-8111-111111111111',
    'c2222222-2222-4222-8222-222222222222');
insert into execution (account_id, user_id, exec_id, order_id, symbol, ts, side, kind, qty, price,
  fee, fee_coin, maker)
  select id, user_id, 'e1', 'o1', 'BTCUSDT', now(), 'buy', 'trade', 1, 100, 0.1, 'USDT', false
  from exchange_account where user_id in ('c1111111-1111-4111-8111-111111111111',
    'c2222222-2222-4222-8222-222222222222');

-- Columns -------------------------------------------------------------------------------------

select is(
  (select array_agg(no_plan) from execution where user_id = 'c1111111-1111-4111-8111-111111111111'), array[false],
  'a fill starts as part of some plan or none yet');
insert into journal (user_id, trade_plan_id, taken, fill_price)
  values ('c1111111-1111-4111-8111-111111111111', (select id from trade_plan where user_id = 'c1111111-1111-4111-8111-111111111111'), true, 100);
select is(
  (select array_agg(from_fills) from journal where user_id = 'c1111111-1111-4111-8111-111111111111'), array[false],
  'an entry is made by hand unless a match writes it');

-- Fills ---------------------------------------------------------------------------------------

select lives_ok($$
  update execution set trade_plan_id = (select id from trade_plan where user_id = 'c1111111-1111-4111-8111-111111111111') where user_id = 'c1111111-1111-4111-8111-111111111111'
$$, 'a fill can be linked to its member''s plan');
select throws_ok($$
  update execution set no_plan = true where user_id = 'c1111111-1111-4111-8111-111111111111'
$$, '23514', null, 'a linked fill cannot belong to no plan');
select lives_ok($$
  update execution set no_plan = true, trade_plan_id = null where user_id = 'c1111111-1111-4111-8111-111111111111'
$$, 'an unlinked one can');
select throws_ok($$
  update execution set trade_plan_id = (select id from trade_plan where user_id = 'c2222222-2222-4222-8222-222222222222'), no_plan = false where user_id = 'c1111111-1111-4111-8111-111111111111'
$$, '23503', null, 'another member''s plan cannot be linked');

-- Journal -------------------------------------------------------------------------------------

select throws_ok($$
  insert into journal (user_id, trade_plan_id, taken, from_fills, before_status)
  values ('c1111111-1111-4111-8111-111111111111', (select id from trade_plan where user_id = 'c1111111-1111-4111-8111-111111111111'), true, true, 'armed')
$$, '23514', null, 'a matched entry has a fill price');
select throws_ok($$
  insert into journal (user_id, trade_plan_id, taken, notes, from_fills, before_status)
  values ('c1111111-1111-4111-8111-111111111111', (select id from trade_plan where user_id = 'c1111111-1111-4111-8111-111111111111'), false, 'no', true, 'armed')
$$, '23514', null, 'a matched entry was taken');
select lives_ok($$
  insert into journal (user_id, trade_plan_id, taken, fill_price, from_fills, before_status)
  values ('c1111111-1111-4111-8111-111111111111', (select id from trade_plan where user_id = 'c1111111-1111-4111-8111-111111111111'), true, 100, true, 'armed')
$$, 'one matched entry for a plan');
select throws_ok($$
  insert into journal (user_id, trade_plan_id, taken, fill_price, from_fills, before_status)
  values ('c1111111-1111-4111-8111-111111111111', (select id from trade_plan where user_id = 'c1111111-1111-4111-8111-111111111111'), true, 101, true, 'armed')
$$, '23505', null, 'not two');
select throws_ok($$
  update journal set before_status = null where from_fills
$$, '23514', null, 'a matched entry says where the plan stood');
select throws_ok($$
  update journal set before_status = 'dismissed' where from_fills
$$, '23514', null, 'which is a status a plan can be matched in');
select throws_ok($$
  update journal set before_status = 'armed' where not from_fills
$$, '23514', null, 'an entry made by hand keeps none');
select throws_ok($$
  update journal set before_reason = 'x' where not from_fills
$$, '23514', null, 'nor a reason');
select lives_ok($$
  insert into journal (user_id, trade_plan_id, taken, fill_price)
  values ('c1111111-1111-4111-8111-111111111111', (select id from trade_plan where user_id = 'c1111111-1111-4111-8111-111111111111'), true, 101), ('c1111111-1111-4111-8111-111111111111', (select id from trade_plan where user_id = 'c1111111-1111-4111-8111-111111111111'), true, 102)
$$, 'as many made by hand as the member likes');

-- Access --------------------------------------------------------------------------------------

select ok(not has_table_privilege(r, 'public.' || t, p), r || ' cannot ' || p || ' ' || t)
  from unnest(array['anon', 'authenticated']) as r,
    unnest(array['execution', 'journal']) as t,
    unnest(array['select', 'insert', 'update', 'delete']) as p;

select * from finish();
rollback;
