-- Market data: the reference instruments and the data-health tables (run with `supabase test db`).
begin;
create extension if not exists pgtap with schema extensions;
select plan(12);

select results_eq(
  $$select key, tick_size, multiplier, watched from instrument order by key$$,
  $$values
    ('BTC@cme-continuous'::text, 5::float8, 5::float8, true),
    ('BTCUSD@bitstamp-spot', 0.01, 1, false),
    ('BTCUSDT@binance-spot', 0.01, 1, true),
    ('BTCUSDT@bybit-perp', 0.1, 1, true),
    ('CL@cme-continuous', 0.01, 1000, true),
    ('ES@cme-continuous', 0.25, 50, true),
    ('ETH@cme-continuous', 0.5, 50, false),
    ('ETHUSDT@binance-spot', 0.01, 1, false),
    ('ETHUSDT@bybit-perp', 0.01, 1, false),
    ('GC@cme-continuous', 0.1, 100, true),
    ('MBT@cme-continuous', 5, 0.1, false),
    ('MET@cme-continuous', 0.5, 0.1, false),
    ('NQ@cme-continuous', 0.25, 20, true)$$,
  'the instruments are loaded with checked tick sizes and multipliers, ether hidden'
);

select results_eq(
  $$select key from instrument where session_profile_id is not null order by key$$,
  $$values ('BTC@cme-continuous'::text), ('CL@cme-continuous'), ('ES@cme-continuous'),
    ('ETH@cme-continuous'), ('GC@cme-continuous'), ('MBT@cme-continuous'),
    ('MET@cme-continuous'), ('NQ@cme-continuous')$$,
  'only the eight CME continuous series have session profiles (#15)'
);

select ok(
  (select bool_and(relrowsecurity) from pg_class
    where oid in ('public.candle_hole'::regclass, 'public.feed_status'::regclass)),
  'row level security is on for the data-health tables'
);

select is_empty(
  $$select 1 from information_schema.role_table_grants
    where table_schema = 'public' and table_name in ('candle_hole', 'feed_status')
      and grantee in ('anon', 'authenticated')$$,
  'browsers have no grants on the data-health tables'
);

select lives_ok(
  $$insert into feed_status (instrument_id, cadence, last_bar_close, last_received_at)
      select id, interval '1 minute', '2026-12-21 10:01+00', '2026-12-21 10:01:02+00'
      from instrument where key = 'BTCUSDT@binance-spot';
    insert into candle_hole (instrument_id, ts_open)
      select id, '2026-12-21 10:00+00' from instrument where key = 'BTCUSDT@binance-spot'$$,
  'valid data-health rows insert'
);

select throws_ok(
  $$update feed_status set status = 'unknown'$$, '23514', null, 'feed status is live or stale'
);

select throws_ok(
  $$update feed_status set cadence = interval '0 minutes'$$, '23514', null,
  'a feed cadence is positive'
);

select throws_ok(
  $$insert into candle_hole (instrument_id, ts_open)
      select id, '2026-12-21 10:00:30+00' from instrument where key = 'BTCUSDT@bybit-perp'$$,
  '23514', null, 'a hole is a whole minute'
);

select lives_ok(
  $$update feed_status set source_delay = interval '8 hours'$$, 'a CME source can be late'
);

select throws_ok(
  $$update feed_status set source_delay = interval '-1 minute'$$, '23514', null,
  'a source delay is not negative'
);

set local role authenticated;
select throws_ok($$select * from feed_status$$, '42501', null, 'browsers cannot read feed status');
select throws_ok($$select * from candle_hole$$, '42501', null, 'browsers cannot read holes');
reset role;

select * from finish();
rollback;
