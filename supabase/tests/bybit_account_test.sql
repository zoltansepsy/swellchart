-- Bybit account sync (M9·1, #35): what the database itself guarantees (run with `supabase test db`).
begin;
create extension if not exists pgtap with schema extensions;
select plan(58);

insert into auth.users (id, instance_id, aud, role, email) values
  ('b1111111-1111-4111-8111-111111111111', '00000000-0000-0000-0000-000000000000',
   'authenticated', 'authenticated', 'bybit-a@example.com'),
  ('b2222222-2222-4222-8222-222222222222', '00000000-0000-0000-0000-000000000000',
   'authenticated', 'authenticated', 'bybit-b@example.com');
insert into private.app_user (user_id, role, must_change_password) values
  ('b1111111-1111-4111-8111-111111111111', 'trader', false),
  ('b2222222-2222-4222-8222-222222222222', 'trader', false);
insert into instrument (symbol, venue, kind, tick_size) values ('BYBITTEST', 'test', 'perp', 0.1);
insert into scenario (id, as_of, instrument_id, tf, degree, pattern, direction, position, labels,
  status, score, relative_confidence, invalidation, engine_version, settings_hash)
  select 'bybit-s1', '2026-12-21', id, '1d', 'Minor', 'impulse', 'up', 'in wave 3', '[]', 'active', 1,
    0.5, '{}', 'test', 'test' from instrument where key = 'BYBITTEST@test-perp';
insert into trade_plan (user_id, scenario_id, scenario_as_of, instrument_id,
  analysis_instrument_id, tf, as_of, side, setup_type, entry_kind, entry, entry_price, stop,
  targets, rr_tp1, qty, leverage, risk_usd)
  select u, 'bybit-s1', '2026-12-21', i.id, i.id, '1d', '2026-12-21', 'long', 'wave_3', 'stop', '{}',
    100, 90, '[]', 2, 1, 1, 10
  from instrument i, unnest(array['b1111111-1111-4111-8111-111111111111',
    'b2222222-2222-4222-8222-222222222222']::uuid[]) as u
  where i.key = 'BYBITTEST@test-perp';

insert into exchange_account (user_id, sealed_key, seal_key_id) values
  ('b1111111-1111-4111-8111-111111111111', decode(repeat('ab', 60), 'hex'), 'k'),
  ('b2222222-2222-4222-8222-222222222222', decode(repeat('cd', 60), 'hex'), 'k');
insert into account_snapshot (account_id, ts, read_at, equity_usd, coins)
  select id, '2026-12-23 10:00Z', now(), 1, '{}' from exchange_account
  where user_id in ('b1111111-1111-4111-8111-111111111111',
    'b2222222-2222-4222-8222-222222222222');
insert into position (account_id, symbol, position_idx, ts, side, qty, entry_price, settle_coin,
  auto_add_margin)
  select id, 'BTCUSDT', 0, now(), 'long', 1, 100, 'USDT', false from exchange_account
  where user_id in ('b1111111-1111-4111-8111-111111111111',
    'b2222222-2222-4222-8222-222222222222');
insert into execution (account_id, user_id, exec_id, order_id, symbol, ts, side, kind, qty, price,
  fee, fee_coin, maker)
  select id, user_id, 'e1', 'o1', 'BTCUSDT', now(), 'buy', 'trade', 1, 100, 0.1, 'USDT', false
  from exchange_account where user_id in ('b1111111-1111-4111-8111-111111111111',
    'b2222222-2222-4222-8222-222222222222');

-- Access --------------------------------------------------------------------------------------

select ok(
  (select relrowsecurity from pg_class where oid = ('public.' || t)::regclass),
  t || ' has row level security')
  from unnest(array['exchange_account', 'account_snapshot', 'position', 'execution']) as t;
select ok(not has_table_privilege(r, 'public.' || t, p), r || ' cannot ' || p || ' ' || t)
  from unnest(array['anon', 'authenticated']) as r,
    unnest(array['exchange_account', 'account_snapshot', 'position', 'execution']) as t,
    unnest(array['select', 'insert', 'update', 'delete']) as p;
select policies_are('public', 'exchange_account', array['own rows']);
select policies_are('public', 'execution', array['own rows']);
select policies_are('public', 'account_snapshot', array[]::text[]);
select policies_are('public', 'position', array[]::text[]);

set local role authenticated;
select set_config('request.jwt.claims',
  '{"sub": "b1111111-1111-4111-8111-111111111111", "role": "authenticated", "aal": "aal2"}',
  true);
select throws_ok('select sealed_key from exchange_account', '42501', null,
  'a browser cannot read a sealed key, even its own');
reset role;

-- Checks --------------------------------------------------------------------------------------

select throws_ok($$
  insert into exchange_account (user_id, sealed_key, seal_key_id)
  values ('b1111111-1111-4111-8111-111111111111', decode(repeat('ab', 60), 'hex'), 'k')
$$, '23505', null, 'one account per member');
select throws_ok($$
  update exchange_account set status = 'stopped', reason = 'can_withdraw'
  where user_id = 'b1111111-1111-4111-8111-111111111111'
$$, '23514', null, 'a stopped account holds no key');
select throws_ok($$
  update exchange_account set sealed_key = null, seal_key_id = null
  where user_id = 'b1111111-1111-4111-8111-111111111111'
$$, '23514', null, 'an account without a key is stopped');
select throws_ok($$
  update exchange_account set status = 'blocked'
  where user_id = 'b1111111-1111-4111-8111-111111111111'
$$, '23514', null, 'a problem has a reason');
select throws_ok($$
  update exchange_account set reason = 'clock'
  where user_id = 'b1111111-1111-4111-8111-111111111111'
$$, '23514', null, 'no reason without a problem');
select throws_ok($$
  update account_snapshot set equity_usd = 'NaN'
$$, '23514', null, 'equity is a number');
select throws_ok($$
  update position set qty = 'NaN'
$$, '23514', null, 'a quantity is a number');
select throws_ok($$
  update position set stop = 90
$$, '23514', null, 'a stop says how much it covers');
select throws_ok($$
  update execution set price = 'Infinity'
$$, '23514', null, 'a price is finite');

-- Plans ---------------------------------------------------------------------------------------

select throws_ok($$
  update execution set trade_plan_id = (select id from trade_plan
    where user_id = 'b2222222-2222-4222-8222-222222222222')
  where user_id = 'b1111111-1111-4111-8111-111111111111'
$$, '23503', null, 'a fill cannot point at another member''s plan');
select throws_ok($$
  update execution set user_id = 'b2222222-2222-4222-8222-222222222222', exec_id = 'e2'
  where user_id = 'b1111111-1111-4111-8111-111111111111'
$$, '23503', null, 'a fill''s member is its account''s');
select lives_ok($$
  update execution set trade_plan_id = (select id from trade_plan
    where user_id = 'b1111111-1111-4111-8111-111111111111')
  where user_id = 'b1111111-1111-4111-8111-111111111111'
$$, 'a fill can point at its member''s plan');
delete from trade_plan where user_id = 'b1111111-1111-4111-8111-111111111111';
select is(
  (select array[count(*), count(trade_plan_id)] from execution
    where user_id = 'b1111111-1111-4111-8111-111111111111'),
  array[1, 0]::bigint[], 'deleting a plan keeps the fill');

-- Events --------------------------------------------------------------------------------------

select lives_ok($$
  insert into event (type, payload, user_id)
  values ('account', '{}', 'b1111111-1111-4111-8111-111111111111')
$$, 'account is an event type');
select throws_ok($$
  insert into event (type, payload) values ('account', '{}')
$$, '23514', null, 'an account event needs a member');

-- Cascade -------------------------------------------------------------------------------------

delete from auth.users where id = 'b1111111-1111-4111-8111-111111111111';
select is(
  (select array_agg(user_id::text) from exchange_account
    where user_id in ('b1111111-1111-4111-8111-111111111111',
      'b2222222-2222-4222-8222-222222222222')),
  array['b2222222-2222-4222-8222-222222222222'],
  'removing a user removes only their account');
select is(
  (select array[
    (select count(*) from account_snapshot), (select count(*) from position),
    (select count(*) from execution)]),
  array[1, 1, 1]::bigint[], 'and its snapshots, positions and fills');

select * from finish();
rollback;
