-- The market cap samples: what the database itself guarantees (run with `supabase test db`).
begin;
create extension if not exists pgtap with schema extensions;
select plan(17);

select ok(
  (select bool_and(relrowsecurity) from pg_class
    where oid in ('public.market_cap_sample'::regclass, 'public.market_cap_source'::regclass)),
  'row level security is on for the market cap');
select is_empty(
  $$select 1 from information_schema.role_table_grants
    where table_schema = 'public' and table_name in ('market_cap_sample', 'market_cap_source')
      and grantee in ('anon', 'authenticated')$$,
  'browsers have no grants on the market cap');

create function pg_temp.sample(source text, ts text, total text, btc text) returns text language sql as $f$
  select format('insert into market_cap_sample (source, ts, total_usd, btc_percent, eth_percent) '
    'values (%L, %L, %L, %L, 10)', source, ts, total, btc);
$f$;
select lives_ok(pg_temp.sample('coinlore', '2027-01-13T13:00:00Z', '1.8e12', '55.6'), 'a sample inserts');
select throws_ok(pg_temp.sample('coinlore', '2027-01-13T13:00:00Z', '1.9e12', '55.6'), '23505', null,
  'a time is stored once');
select throws_ok(pg_temp.sample('coinlore', '2027-01-13T13:05:00Z', 'NaN', '55.6'), '23514', null,
  'NaN is refused');
select throws_ok(pg_temp.sample('coinlore', '2027-01-13T13:05:00Z', 'Infinity', '55.6'), '23514', null,
  'infinity is refused');
select throws_ok(pg_temp.sample('coinlore', '2027-01-13T13:05:00Z', '0', '55.6'), '23514', null,
  'zero is refused');
select throws_ok(pg_temp.sample('coinlore', '2027-01-13T13:05:00Z', '1.8e12', '101'), '23514', null,
  'a share over 100 is refused');
select throws_ok(pg_temp.sample('coingecko', '2027-01-13T13:05:00Z', '1.8e12', '55'), '23514', null,
  'an unknown source is refused');
select lives_ok(pg_temp.sample('coinmarketcap', '2027-01-13T13:00:00Z', '1.9e12', '55'),
  'another source is another series');
select lives_ok($$insert into market_cap_sample (source, ts, total_usd, btc_percent)
  values ('coinmarketcap', '2017-08-17T00:00:00Z', 1.4e11, 50.6)$$, 'an unknown ether share is null');
select throws_ok($$insert into market_cap_sample (source, ts, total_usd, btc_percent, eth_percent)
  values ('coinmarketcap', '2017-08-17T00:05:00Z', 1.4e11, 50.6, 0)$$, '23514', null, 'and never zero');
select lives_ok($$insert into market_cap_sample (source, ts, total_usd)
  values ('coinmarketcap', '2017-08-17T00:10:00Z', 1.4e11)$$, 'both shares can be unknown');

select lives_ok($$insert into market_cap_source (source, tried_at, error)
  values ('coinlore', now(), 'absurd')$$, 'a source never read says why');
select throws_ok($$update market_cap_source set error = null$$, '23514', null,
  'a source needs a read time or an error');
select throws_ok($$update market_cap_source set error = 'broken'$$, '23514', null,
  'an unknown error is refused');
select throws_ok($$update market_cap_source set held = '{}'$$, '23514', null,
  'what is held is a list');

select * from finish();
rollback;
