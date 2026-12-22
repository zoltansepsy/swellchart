-- CME futures tables (run with `supabase test db`).
begin;
create extension if not exists pgtap with schema extensions;
select plan(14);

select ok(
  (select bool_and(relrowsecurity) from pg_class
    where oid in ('public.futures_contract'::regclass, 'public.candle_fill'::regclass,
                  'public.databento_cost'::regclass)),
  'row level security is on for the CME tables'
);

select is_empty(
  $$select 1 from information_schema.role_table_grants
    where table_schema = 'public'
      and table_name in ('futures_contract', 'candle_fill', 'databento_cost')
      and grantee in ('anon', 'authenticated')$$,
  'anon and authenticated have no grants on them'
);

insert into instrument (symbol, venue, kind, tick_size, multiplier, watched)
values ('ESZ2026', 'cme', 'future', 0.25, 50, false);

select lives_ok(
  $$insert into futures_contract (instrument_id, continuous_id, contract_symbol, raw_symbol, databento_id, expiration)
    select f.id, c.id, 'ESZ2026', 'ESZ6', 4242, '2026-12-18 14:30+00'
    from instrument f, instrument c where f.key = 'ESZ2026@cme-future' and c.key = 'ES@cme-continuous'$$,
  'a futures contract can be stored'
);
select lives_ok(
  $$insert into candle_fill (instrument_id, ts_open, source_instrument_id, source_contract)
    select b.id, '2026-12-21 10:04+00', m.id, 'MBTZ2026'
    from instrument b, instrument m where b.key = 'BTC@cme-continuous' and m.key = 'MBT@cme-continuous'$$,
  'a fill-in minute can be stored'
);
select lives_ok(
  $$insert into databento_cost (requested_at, purpose, outcome, dataset, data_schema, stype_in, symbols,
                               start_at, end_at, estimated_usd, budget_usd)
    values (now(), 'backfill', 'pending', 'GLBX.MDP3', 'ohlcv-1m', 'continuous', array['ES.v.0'],
            '2026-12-14 00:00+00', '2026-12-21 00:00+00', 0.5, 25)$$,
  'a cost row can be stored'
);

select throws_ok(
  $$insert into futures_contract (instrument_id, continuous_id, contract_symbol, raw_symbol, databento_id)
    select f.id, c.id, 'ESZ2026', 'ESZ6', 4243
    from instrument f, instrument c where f.key = 'ES@cme-continuous' and c.key = 'ES@cme-continuous'$$,
  '23505',
  null,
  'a continuous series has each contract symbol once'
);
select throws_ok(
  $$insert into databento_cost (requested_at, purpose, outcome, dataset, data_schema, stype_in, symbols,
                               start_at, end_at, estimated_usd)
    values (now(), 'other', 'pending', 'GLBX.MDP3', 'ohlcv-1m', 'continuous', array['ES.v.0'],
            '2026-12-14 00:00+00', '2026-12-21 00:00+00', 0.5)$$,
  '23514', null, 'the purpose is one of backfill, live, check'
);
select throws_ok(
  $$insert into databento_cost (requested_at, purpose, outcome, dataset, data_schema, stype_in, symbols,
                               start_at, end_at, estimated_usd)
    values (now(), 'live', 'other', 'GLBX.MDP3', 'ohlcv-1m', 'continuous', array['ES.v.0'],
            '2026-12-14 00:00+00', '2026-12-21 00:00+00', 0.5)$$,
  '23514', null, 'the outcome is a known one'
);
select throws_ok(
  $$insert into databento_cost (requested_at, purpose, outcome, dataset, data_schema, stype_in, symbols,
                               start_at, end_at, estimated_usd)
    values (now(), 'live', 'pending', 'GLBX.MDP3', 'mbo', 'continuous', array['ES.v.0'],
            '2026-12-14 00:00+00', '2026-12-21 00:00+00', 0.5)$$,
  '23514', null, 'only ohlcv-1m and definition requests are logged'
);
select throws_ok(
  $$insert into databento_cost (requested_at, purpose, outcome, dataset, data_schema, stype_in, symbols,
                               start_at, end_at, estimated_usd)
    values (now(), 'live', 'pending', 'GLBX.MDP3', 'ohlcv-1m', 'continuous', array['ES.v.0'],
            '2026-12-14 00:00+00', '2026-12-21 00:00+00', -1)$$,
  '23514', null, 'an estimate cannot be negative'
);
select throws_ok(
  $$insert into databento_cost (requested_at, purpose, outcome, dataset, data_schema, stype_in, symbols,
                               start_at, end_at, estimated_usd)
    values (now(), 'live', 'pending', 'GLBX.MDP3', 'ohlcv-1m', 'continuous', array['ES.v.0'],
            '2026-12-14 00:00+00', '2026-12-14 00:00+00', 0.5)$$,
  '23514', null, 'a request covers a positive range'
);
select throws_ok(
  $$insert into candle_fill (instrument_id, ts_open, source_instrument_id, source_contract)
    select b.id, '2026-12-21 10:00:30+00', m.id, 'MBTZ2026'
    from instrument b, instrument m where b.key = 'BTC@cme-continuous' and m.key = 'MBT@cme-continuous'$$,
  '23514', null, 'a fill-in minute is minute-aligned'
);

set local role authenticated;
select throws_ok('select * from databento_cost', '42501', null, 'members cannot read the cost log');
select throws_ok('select * from candle_fill', '42501', null, 'members cannot read the fill-ins');
reset role;

select * from finish();
rollback;
