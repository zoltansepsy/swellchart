-- The market readings: what the database itself guarantees (run with `supabase test db`).
begin;
create extension if not exists pgtap with schema extensions;
select plan(14);

-- Access --------------------------------------------------------------------------------------

select ok(
  (select bool_and(relrowsecurity) from pg_class
    where oid in ('public.market_metric'::regclass, 'public.market_metric_source'::regclass)),
  'row level security is on for the market readings');
select is_empty(
  $$select 1 from information_schema.role_table_grants
    where table_schema = 'public' and table_name in ('market_metric', 'market_metric_source')
      and grantee in ('anon', 'authenticated')$$,
  'browsers have no grants on the market readings');

-- market_metric -------------------------------------------------------------------------------

create function pg_temp.point(metric text, source text, value text) returns text language sql as $f$
  select format('insert into market_metric values (%L, %L, %L, %L, now())',
    metric, source, '2027-01-13T13:00:00Z', value);
$f$;
select lives_ok(pg_temp.point('long_short', 'binance', '1.39'), 'a reading inserts');
select lives_ok(pg_temp.point('long_short', 'bybit', '1.82'), 'another source is another series');
select throws_ok(pg_temp.point('long_short', 'binance', '1.40'), '23505', null, 'an hour is stored once a series');
select throws_ok(pg_temp.point('implied_volatility', 'deribit', 'NaN'), '23514', null, 'NaN is refused');
select throws_ok(pg_temp.point('implied_volatility', 'deribit', 'Infinity'), '23514', null, 'infinity is refused');
select throws_ok(pg_temp.point('implied_volatility', 'deribit', '0'), '23514', null, 'zero is refused');
select throws_ok(pg_temp.point('implied_volatility', 'binance', '46'), '23514', null,
  'volatility comes from Deribit only');
select throws_ok(pg_temp.point('long_short', 'deribit', '1.2'), '23514', null, 'Deribit has no ratio');
select throws_ok(pg_temp.point('open_interest', 'binance', '1'), '23514', null, 'an unknown reading is refused');

-- market_metric_source ------------------------------------------------------------------------

select lives_ok($$insert into market_metric_source values ('long_short', 'binance', now(), null, 'refused')$$,
  'a series never read says why');
select throws_ok($$insert into market_metric_source values ('long_short', 'bybit', now(), null, null)$$, '23514', null,
  'a series needs a read time or an error');
select throws_ok($$insert into market_metric_source values ('long_short', 'bybit', now(), now(), 'broken')$$, '23514',
  null, 'an unknown error is refused');

select * from finish();
rollback;
