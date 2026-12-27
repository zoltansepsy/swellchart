-- CME session profiles, windows and holidays (#15; run with `supabase test db`).
begin;
create extension if not exists pgtap with schema extensions;
select plan(12);

select results_eq(
  $$select key, session_profile_id from instrument
    where session_profile_id is not null order by key$$,
  $$values
    ('BTC@cme-continuous'::text, 'cme-crypto'::text),
    ('CL@cme-continuous', 'cme-energy'),
    ('ES@cme-continuous', 'cme-equity-index'),
    ('ETH@cme-continuous', 'cme-crypto'),
    ('GC@cme-continuous', 'cme-metals'),
    ('MBT@cme-continuous', 'cme-crypto'),
    ('MET@cme-continuous', 'cme-crypto'),
    ('NQ@cme-continuous', 'cme-equity-index')$$,
  'the eight CME continuous series are linked to their session profiles'
);

select is((select count(*) from session_window), 32::bigint, 'there are 32 weekly windows');

select results_eq(
  $$select profile_id, count(*) from session_holiday group by profile_id order by profile_id$$,
  $$values ('cme-crypto'::text, 61::bigint), ('cme-energy', 115), ('cme-equity-index', 123),
    ('cme-metals', 115)$$,
  'holiday rows per profile'
);

select is_empty(
  $$select 1 from session_window
    where profile_id = 'cme-crypto' and kind = 'weekend'
      and (valid_to is null or valid_to > date '2026-05-29')$$,
  'no crypto weekend window is valid from 2026-05-29 (24/7 trading)'
);

select is_empty(
  $$select 1 from session_holiday
    where profile_id = 'cme-crypto' and ts_reopen > timestamptz '2026-05-29 21:30+00'$$,
  'crypto has no holiday closure after 24/7 trading starts'
);

select is(
  (select ts_close || ' ' || ts_reopen from session_holiday h
    where profile_id = 'cme-equity-index' and name = 'Thanksgiving Day' and ts_close >= '2026-01-01'
      and ts_close < '2027-01-01')::text,
  (timestamptz '2026-11-26 18:00+00')::text || ' ' || (timestamptz '2026-11-26 23:00+00')::text,
  'equity Thanksgiving 2026 is 12:00-17:00 CST in UTC'
);

select is(
  (select ts_close from session_holiday
    where profile_id = 'cme-equity-index' and ts_close >= '2026-07-01' and ts_close < '2026-07-10'),
  timestamptz '2026-07-03 17:00+00',
  'equity 2026-07-03 closes at 12:00 CDT'
);

select ok(
  (select bool_and(relrowsecurity) from pg_class
    where oid in ('public.session_profile'::regclass, 'public.session_window'::regclass,
                  'public.session_holiday'::regclass, 'public.session_break'::regclass,
                  'public.gap'::regclass)),
  'row level security is on for the session and gap tables'
);

select is_empty(
  $$select 1 from information_schema.role_table_grants
    where table_schema = 'public'
      and table_name in ('session_profile', 'session_window', 'session_holiday', 'session_break', 'gap')
      and grantee in ('anon', 'authenticated')$$,
  'browsers have no grants on the session and gap tables'
);

select throws_ok(
  $$insert into session_holiday (profile_id, ts_close, ts_reopen, name, verification)
    values ('cme-metals', '2030-01-01 18:00+00', '2030-01-01 23:00+00', 'x', 'guess')$$,
  '23514',
  null,
  'a holiday verification must be a known value'
);

insert into session_break (instrument_id, contract_symbol, ts_close, ts_reopen, kind)
select id, 'BTCF2027', '2026-12-11 22:00+00', '2026-12-13 23:00+00', 'weekend'
from instrument where key = 'BTC@cme-continuous';

insert into gap (instrument_id, kind, tier, formed_at, direction, zone_low, zone_high, fill_target,
                 session_break_id)
select i.id, 'cme_session', 'primary', '2026-12-13 23:01+00', 'up', 100, 101, 100, b.id
from instrument i, session_break b where i.key = 'BTC@cme-continuous';

select throws_ok(
  $$insert into gap (instrument_id, kind, tier, formed_at, direction, zone_low, zone_high, fill_target,
                     session_break_id)
    select i.id, 'cme_session', 'primary', '2026-12-13 23:01+00', 'up', 100, 101, 100, b.id
    from instrument i, session_break b where i.key = 'BTC@cme-continuous'$$,
  '23505',
  null,
  'a session break has at most one gap'
);

select col_not_null('session_window', 'splits_day', 'splits_day is required');

select * from finish();
rollback;
