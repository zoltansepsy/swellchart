-- Crypto market data: funding, quotes, risk tiers and backfill progress (run with `supabase test db`).
begin;
create extension if not exists pgtap with schema extensions;
select plan(19);

select ok(
  (select bool_and(relrowsecurity) from pg_class
    where oid in ('public.funding_rate'::regclass, 'public.perp_quote'::regclass,
                  'public.risk_tier'::regclass, 'public.backfill_progress'::regclass,
                  'public.dispatch_watermark'::regclass)),
  'row level security is on for the crypto market-data tables'
);

select is_empty(
  $$select 1 from information_schema.role_table_grants
    where table_schema = 'public'
      and table_name in ('funding_rate', 'perp_quote', 'risk_tier', 'backfill_progress', 'dispatch_watermark')
      and grantee in ('anon', 'authenticated')$$,
  'anon and authenticated have no grants on them'
);

select lives_ok(
  $$insert into funding_rate (instrument_id, ts, rate)
    select id, '2026-12-21 08:00+00', 0.0001 from instrument where key = 'BTCUSDT@bybit-perp'$$,
  'a funding settlement can be stored'
);
select lives_ok(
  $$insert into perp_quote (instrument_id, ts, mark_price, index_price, funding_rate, fetched_at)
    select id, now(), 100000, 99990, 0.0001, now() from instrument where key = 'BTCUSDT@bybit-perp'$$,
  'a quote can be stored'
);
select lives_ok(
  $$insert into risk_tier (instrument_id, tier_id, risk_limit_value, maintenance_margin_rate,
                           initial_margin_rate, max_leverage, mm_deduction, fetched_at)
    select id, 1, 300000, 0.0033, 0.0066, 150, 0, now() from instrument where key = 'BTCUSDT@bybit-perp'$$,
  'a risk tier can be stored'
);
select lives_ok(
  $$insert into backfill_progress (instrument_id, tf, start_at, done_until)
    select id, '1m', '2026-12-01 00:00+00', '2026-12-08 00:00+00' from instrument where key = 'BTCUSDT@bybit-perp'$$,
  'backfill progress can be stored'
);

select throws_ok(
  $$insert into funding_rate (instrument_id, ts, rate)
    select id, '2026-12-21 08:00+00', 0.0002 from instrument where key = 'BTCUSDT@bybit-perp'$$,
  '23505', null, 'a funding settlement is stored once'
);
select throws_ok(
  $$insert into risk_tier (instrument_id, tier_id, risk_limit_value, maintenance_margin_rate,
                           initial_margin_rate, max_leverage, fetched_at)
    select id, 2, 2000000, 0.005, 0.003, 100, now() from instrument where key = 'BTCUSDT@bybit-perp'$$,
  '23514', null, 'the initial margin rate must exceed the maintenance margin rate'
);
select throws_ok(
  $$insert into risk_tier (instrument_id, tier_id, risk_limit_value, maintenance_margin_rate,
                           initial_margin_rate, max_leverage, fetched_at)
    select id, 2, 2000000, 0.005, 0.01, 0.5, now() from instrument where key = 'BTCUSDT@bybit-perp'$$,
  '23514', null, 'the max leverage is at least 1'
);
select throws_ok(
  $$update perp_quote set mark_price = 0$$,
  '23514', null, 'the mark price is positive'
);
select throws_ok(
  $$update backfill_progress set done_until = start_at - interval '1 day'$$,
  '23514', null, 'progress never ends before it starts'
);
select throws_ok(
  $$update backfill_progress set tf = '5m'$$,
  '23514', null, 'progress is for a known timeframe'
);

select lives_ok(
  $$insert into dispatch_watermark (instrument_id, tf, as_of)
    select id, '15m', '2026-12-21 10:15+00' from instrument where key = 'BTCUSDT@bybit-perp'$$,
  'a dispatch watermark can be stored'
);
select lives_ok(
  $$update dispatch_watermark set revised_from = '2026-12-21 10:00+00'$$,
  'a pending revision can be stored without a newer close'
);
select throws_ok(
  $$update dispatch_watermark set tf = '5m'$$, '23514', null, 'a watermark is for a known timeframe'
);
select throws_ok(
  $$insert into dispatch_watermark (instrument_id, tf, as_of)
    select id, '15m', now() from instrument where key = 'BTCUSDT@bybit-perp'$$,
  '23505', null, 'a watermark is stored once per instrument and timeframe'
);

set local role authenticated;
select throws_ok(
  $$select * from risk_tier$$, '42501', null, 'members cannot read risk tiers directly'
);
select throws_ok(
  $$select * from backfill_progress$$, '42501', null, 'members cannot read backfill progress'
);
select throws_ok(
  $$select * from dispatch_watermark$$, '42501', null, 'members cannot read dispatch watermarks'
);
reset role;

select * from finish();
rollback;
