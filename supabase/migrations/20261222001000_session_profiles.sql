-- CME session schedules (#15): four dated profiles, their weekly break windows, CME holiday closures
-- 2017-2027, and the links from the CME continuous instruments. Also the columns and indexes
-- session gap detection needs. Times are America/Chicago (CT) wall-clock times.
--
-- Sources (checked 2026-12-22):
--   CME holiday calendar  https://www.cmegroup.com/tools-information/holiday-calendar.html
--   CME 24/7 crypto: press release 2026-06-01, the client-facing 24/7 overview PDF and the FAQ
--     (24/7 includes holidays), and ClearPort notice 20260521 (one-time 16:00-16:30 CT window on
--     2026-05-29, 24/7 from 16:30 CT)
--   ES/NQ 15:15-15:30 CT halt removed from 2021-06-28: CME rule certification to the CFTC
--     (filing 061421), confirmed by AMP Futures and Tradovate notices
--   Day-of-mourning closures: CME press release 2018-12-02 (G. H. W. Bush) and CME notice for
--     2025-01-09 (J. Carter): US equity index halted 08:30 CT; crypto, energy and metals regular
--   Holiday hours: CME holiday PDFs (Memorial Day 2023, Thanksgiving 2023), CME Good Friday 2023
--     advisory, AMP Futures (Thanksgiving 2021), DTN IQFeed holiday notices (MLK 2022/2023,
--     Thanksgiving 2022, Good Friday 2023), and the QuantConnect Lean market-hours database
--     https://github.com/QuantConnect/Lean/blob/master/Data/market-hours/market-hours-database.json
-- session_holiday.verification says how each row was checked:
--   cme          a CME notice or calendar
--   broker       a broker or data vendor notice (AMP, DTN)
--   lean         agrees with the Lean database and CME's pattern for that holiday; no CME notice found
--   inferred     no source found; follows CME's pattern for that holiday
--   provisional  2027: CME publishes each holiday's hours about two weeks ahead
-- lean, inferred and provisional rows are unverified: docs/decisions.md lists them.

-- Columns ----------------------------------------------------------------------------------------

-- Whether a break ends a 1d_session bar (a CME trading day). Not the ES/NQ 15:15 halt, and not the
-- 24/7 Saturday window: weekend trading belongs to Monday's trade date.
alter table session_window add column splits_day boolean not null default true;

alter table session_holiday
  add column verification text not null
    check (verification in ('cme', 'broker', 'lean', 'inferred', 'provisional'));

-- ts_close/ts_reopen are the scheduled closure (unscheduled: the empty stretch). These record the
-- bars the prices came from, and why a price is missing.
alter table session_break
  add column last_bar_at timestamptz,
  add column first_bar_at timestamptz,
  add column notes text,
  add constraint session_break_reopens_after_close check (ts_reopen > ts_close);

create index session_break_close_idx on session_break (instrument_id, ts_close);

-- One computed gap per break.
create unique index gap_session_break_idx on gap (session_break_id)
  where session_break_id is not null;

-- Profiles ---------------------------------------------------------------------------------------

insert into session_profile (id, name, notes) values
  ('cme-crypto', 'CME crypto (BTC, MBT)',
   'Until 2026-05-28: Sunday 17:00 to Friday 16:00 CT, daily break 16:00-17:00 CT. From 2026-05-29: '
   '24/7 including holidays, with a Monday-Friday 16:00-16:02 CT window and a Saturday 02:00-04:00 '
   'CT window; 2026-05-29 had a one-time 16:00-16:30 CT window.'),
  ('cme-equity-index', 'CME equity index (ES, NQ)',
   'Sunday 17:00 to Friday 16:00 CT, daily break 16:00-17:00 CT; a 15:15-15:30 CT halt Monday to '
   'Friday until 2021-06-25.'),
  ('cme-metals', 'COMEX metals (GC)', 'Sunday 17:00 to Friday 16:00 CT, daily break 16:00-17:00 CT.'),
  ('cme-energy', 'NYMEX energy (CL)', 'Sunday 17:00 to Friday 16:00 CT, daily break 16:00-17:00 CT.');

-- Weekly windows (valid_to is exclusive and applies to the local date the break starts on) ---------

insert into session_window
  (profile_id, valid_from, valid_to, kind, weekday, start_time, end_weekday, end_time, splits_day)
select p, date '2017-12-01', null::date, 'weekend', 5, time '16:00', 7, time '17:00', true
from unnest(array['cme-equity-index', 'cme-metals', 'cme-energy']) p
union all
select p, date '2017-12-01', null::date, 'daily_maint', d, time '16:00', d, time '17:00', true
from unnest(array['cme-equity-index', 'cme-metals', 'cme-energy']) p, generate_series(1, 4) d
union all
select 'cme-equity-index', date '2017-12-01', date '2021-06-28', 'daily_maint', d, time '15:15', d,
  time '15:30', false
from generate_series(1, 5) d
union all
select 'cme-crypto', date '2017-12-01', date '2026-05-29', 'weekend', 5, time '16:00', 7, time '17:00',
  true
union all
select 'cme-crypto', date '2017-12-01', date '2026-05-29', 'daily_maint', d, time '16:00', d,
  time '17:00', true
from generate_series(1, 4) d
union all
select 'cme-crypto', date '2026-05-29', null::date, 'daily_maint', d, time '16:00', d, time '16:02', true
from generate_series(1, 5) d
union all
select 'cme-crypto', date '2026-05-29', date '2026-05-30', 'daily_maint', 5, time '16:00', 5,
  time '16:30', true
union all
select 'cme-crypto', date '2026-05-29', null::date, 'sat_maint', 6, time '02:00', 6, time '04:00', false;

-- Holidays ---------------------------------------------------------------------------------------
-- grp: eq = cme-equity-index, em = cme-metals and cme-energy (same hours), cr = cme-crypto (until
-- 2026-05-29; 24/7 trading includes holidays). Each row is one closure, CT wall-clock times.
-- Templates (CT):
--   eq: holiday halt 12:00, reopen 17:00 the same day; the day after Thanksgiving, July 3 (before a
--       weekday July 4) and Christmas Eve close at 12:15; Christmas or New Year's Day on a weekday:
--       closed from the day before at 16:00; Good Friday closed, except in jobs-report years
--       (2021, 2023, 2026): open until 08:15.
--   em: holiday halt 12:00 until 2021, 13:30 from 2022; the day after Thanksgiving 12:45 until
--       2024, 13:45 from 2025; Christmas Eve 12:45; Good Friday closed.
--   cr: like eq until 2021 (the day after Thanksgiving 12:45 in 2021); from 2022 it trades through
--       Monday holidays, Juneteenth and Thanksgiving Day with the normal break; Good Friday 2023
--       and 2026 open until 10:15.
--   A holiday on a Friday: halt 12:00 and stay closed for the weekend.

with h (grp, close_ct, reopen_ct, name, verification) as (values
  ('eq', '2016-12-30 16:00', '2017-01-02 17:00', 'New Year''s Day', 'lean'),
  ('em', '2016-12-30 16:00', '2017-01-02 17:00', 'New Year''s Day', 'lean'),
  ('eq', '2017-01-16 12:00', '2017-01-16 17:00', 'Martin Luther King Jr. Day', 'lean'),
  ('em', '2017-01-16 12:00', '2017-01-16 17:00', 'Martin Luther King Jr. Day', 'lean'),
  ('eq', '2017-02-20 12:00', '2017-02-20 17:00', 'Presidents'' Day', 'lean'),
  ('em', '2017-02-20 12:00', '2017-02-20 17:00', 'Presidents'' Day', 'lean'),
  ('eq', '2017-04-13 16:00', '2017-04-16 17:00', 'Good Friday', 'lean'),
  ('em', '2017-04-13 16:00', '2017-04-16 17:00', 'Good Friday', 'lean'),
  ('eq', '2017-05-29 12:00', '2017-05-29 17:00', 'Memorial Day', 'lean'),
  ('em', '2017-05-29 12:00', '2017-05-29 17:00', 'Memorial Day', 'lean'),
  ('eq', '2017-07-03 12:15', '2017-07-03 17:00', 'Independence Day eve', 'lean'),
  ('eq', '2017-07-04 12:00', '2017-07-04 17:00', 'Independence Day', 'lean'),
  ('em', '2017-07-04 12:00', '2017-07-04 17:00', 'Independence Day', 'lean'),
  ('eq', '2017-09-04 12:00', '2017-09-04 17:00', 'Labor Day', 'lean'),
  ('em', '2017-09-04 12:00', '2017-09-04 17:00', 'Labor Day', 'lean'),
  ('eq', '2017-11-23 12:00', '2017-11-23 17:00', 'Thanksgiving Day', 'lean'),
  ('em', '2017-11-23 12:00', '2017-11-23 17:00', 'Thanksgiving Day', 'lean'),
  ('eq', '2017-11-24 12:15', '2017-11-26 17:00', 'Day after Thanksgiving', 'lean'),
  ('em', '2017-11-24 12:45', '2017-11-26 17:00', 'Day after Thanksgiving', 'lean'),
  ('eq', '2017-12-22 16:00', '2017-12-25 17:00', 'Christmas Day', 'lean'),
  ('em', '2017-12-22 16:00', '2017-12-25 17:00', 'Christmas Day', 'lean'),
  ('cr', '2017-12-22 16:00', '2017-12-25 17:00', 'Christmas Day', 'lean'),
  ('eq', '2017-12-29 16:00', '2018-01-01 17:00', 'New Year''s Day', 'lean'),
  ('em', '2017-12-29 16:00', '2018-01-01 17:00', 'New Year''s Day', 'lean'),
  ('cr', '2017-12-29 16:00', '2018-01-01 17:00', 'New Year''s Day', 'lean'),
  ('eq', '2018-01-15 12:00', '2018-01-15 17:00', 'Martin Luther King Jr. Day', 'lean'),
  ('em', '2018-01-15 12:00', '2018-01-15 17:00', 'Martin Luther King Jr. Day', 'lean'),
  ('cr', '2018-01-15 12:00', '2018-01-15 17:00', 'Martin Luther King Jr. Day', 'lean'),
  ('eq', '2018-02-19 12:00', '2018-02-19 17:00', 'Presidents'' Day', 'lean'),
  ('em', '2018-02-19 12:00', '2018-02-19 17:00', 'Presidents'' Day', 'lean'),
  ('cr', '2018-02-19 12:00', '2018-02-19 17:00', 'Presidents'' Day', 'inferred'),
  ('eq', '2018-03-29 16:00', '2018-04-01 17:00', 'Good Friday', 'lean'),
  ('em', '2018-03-29 16:00', '2018-04-01 17:00', 'Good Friday', 'lean'),
  ('cr', '2018-03-29 16:00', '2018-04-01 17:00', 'Good Friday', 'lean'),
  ('eq', '2018-05-28 12:00', '2018-05-28 17:00', 'Memorial Day', 'lean'),
  ('em', '2018-05-28 12:00', '2018-05-28 17:00', 'Memorial Day', 'lean'),
  ('cr', '2018-05-28 12:00', '2018-05-28 17:00', 'Memorial Day', 'lean'),
  ('eq', '2018-07-03 12:15', '2018-07-03 17:00', 'Independence Day eve', 'lean'),
  ('cr', '2018-07-03 12:15', '2018-07-03 17:00', 'Independence Day eve', 'lean'),
  ('eq', '2018-07-04 12:00', '2018-07-04 17:00', 'Independence Day', 'lean'),
  ('em', '2018-07-04 12:00', '2018-07-04 17:00', 'Independence Day', 'lean'),
  ('cr', '2018-07-04 12:00', '2018-07-04 17:00', 'Independence Day', 'lean'),
  ('eq', '2018-09-03 12:00', '2018-09-03 17:00', 'Labor Day', 'lean'),
  ('em', '2018-09-03 12:00', '2018-09-03 17:00', 'Labor Day', 'lean'),
  ('cr', '2018-09-03 12:00', '2018-09-03 17:00', 'Labor Day', 'lean'),
  ('eq', '2018-11-22 12:00', '2018-11-22 17:00', 'Thanksgiving Day', 'lean'),
  ('em', '2018-11-22 12:00', '2018-11-22 17:00', 'Thanksgiving Day', 'lean'),
  ('cr', '2018-11-22 12:00', '2018-11-22 17:00', 'Thanksgiving Day', 'lean'),
  ('eq', '2018-11-23 12:15', '2018-11-25 17:00', 'Day after Thanksgiving', 'lean'),
  ('em', '2018-11-23 12:45', '2018-11-25 17:00', 'Day after Thanksgiving', 'lean'),
  ('cr', '2018-11-23 12:15', '2018-11-25 17:00', 'Day after Thanksgiving', 'lean'),
  ('eq', '2018-12-05 08:30', '2018-12-05 17:00', 'National Day of Mourning (George H. W. Bush)', 'cme'),
  ('eq', '2018-12-24 12:15', '2018-12-25 17:00', 'Christmas Day', 'lean'),
  ('em', '2018-12-24 12:45', '2018-12-25 17:00', 'Christmas Day', 'lean'),
  ('cr', '2018-12-24 12:15', '2018-12-25 17:00', 'Christmas Day', 'lean'),
  ('eq', '2018-12-31 16:00', '2019-01-01 17:00', 'New Year''s Day', 'lean'),
  ('em', '2018-12-31 16:00', '2019-01-01 17:00', 'New Year''s Day', 'lean'),
  ('cr', '2018-12-31 16:00', '2019-01-01 17:00', 'New Year''s Day', 'lean'),
  ('eq', '2019-01-21 12:00', '2019-01-21 17:00', 'Martin Luther King Jr. Day', 'lean'),
  ('em', '2019-01-21 12:00', '2019-01-21 17:00', 'Martin Luther King Jr. Day', 'lean'),
  ('cr', '2019-01-21 12:00', '2019-01-21 17:00', 'Martin Luther King Jr. Day', 'lean'),
  ('eq', '2019-02-18 12:00', '2019-02-18 17:00', 'Presidents'' Day', 'lean'),
  ('em', '2019-02-18 12:00', '2019-02-18 17:00', 'Presidents'' Day', 'lean'),
  ('cr', '2019-02-18 12:00', '2019-02-18 17:00', 'Presidents'' Day', 'lean'),
  ('eq', '2019-04-18 16:00', '2019-04-21 17:00', 'Good Friday', 'lean'),
  ('em', '2019-04-18 16:00', '2019-04-21 17:00', 'Good Friday', 'lean'),
  ('cr', '2019-04-18 16:00', '2019-04-21 17:00', 'Good Friday', 'lean'),
  ('eq', '2019-05-27 12:00', '2019-05-27 17:00', 'Memorial Day', 'lean'),
  ('em', '2019-05-27 12:00', '2019-05-27 17:00', 'Memorial Day', 'lean'),
  ('cr', '2019-05-27 12:00', '2019-05-27 17:00', 'Memorial Day', 'lean'),
  ('eq', '2019-07-03 12:15', '2019-07-03 17:00', 'Independence Day eve', 'lean'),
  ('cr', '2019-07-03 12:15', '2019-07-03 17:00', 'Independence Day eve', 'lean'),
  ('eq', '2019-07-04 12:00', '2019-07-04 17:00', 'Independence Day', 'lean'),
  ('em', '2019-07-04 12:00', '2019-07-04 17:00', 'Independence Day', 'lean'),
  ('cr', '2019-07-04 12:00', '2019-07-04 17:00', 'Independence Day', 'lean'),
  ('eq', '2019-09-02 12:00', '2019-09-02 17:00', 'Labor Day', 'lean'),
  ('em', '2019-09-02 12:00', '2019-09-02 17:00', 'Labor Day', 'lean'),
  ('cr', '2019-09-02 12:00', '2019-09-02 17:00', 'Labor Day', 'lean'),
  ('eq', '2019-11-28 12:00', '2019-11-28 17:00', 'Thanksgiving Day', 'lean'),
  ('em', '2019-11-28 12:00', '2019-11-28 17:00', 'Thanksgiving Day', 'lean'),
  ('cr', '2019-11-28 12:00', '2019-11-28 17:00', 'Thanksgiving Day', 'lean'),
  ('eq', '2019-11-29 12:15', '2019-12-01 17:00', 'Day after Thanksgiving', 'lean'),
  ('em', '2019-11-29 12:45', '2019-12-01 17:00', 'Day after Thanksgiving', 'lean'),
  ('cr', '2019-11-29 12:15', '2019-12-01 17:00', 'Day after Thanksgiving', 'lean'),
  ('eq', '2019-12-24 12:15', '2019-12-25 17:00', 'Christmas Day', 'lean'),
  ('em', '2019-12-24 12:45', '2019-12-25 17:00', 'Christmas Day', 'lean'),
  ('cr', '2019-12-24 12:15', '2019-12-25 17:00', 'Christmas Day', 'lean'),
  ('eq', '2019-12-31 16:00', '2020-01-01 17:00', 'New Year''s Day', 'lean'),
  ('em', '2019-12-31 16:00', '2020-01-01 17:00', 'New Year''s Day', 'lean'),
  ('cr', '2019-12-31 16:00', '2020-01-01 17:00', 'New Year''s Day', 'lean'),
  ('eq', '2020-01-20 12:00', '2020-01-20 17:00', 'Martin Luther King Jr. Day', 'lean'),
  ('em', '2020-01-20 12:00', '2020-01-20 17:00', 'Martin Luther King Jr. Day', 'lean'),
  ('cr', '2020-01-20 12:00', '2020-01-20 17:00', 'Martin Luther King Jr. Day', 'lean'),
  ('eq', '2020-02-17 12:00', '2020-02-17 17:00', 'Presidents'' Day', 'lean'),
  ('em', '2020-02-17 12:00', '2020-02-17 17:00', 'Presidents'' Day', 'lean'),
  ('cr', '2020-02-17 12:00', '2020-02-17 17:00', 'Presidents'' Day', 'lean'),
  ('eq', '2020-04-09 16:00', '2020-04-12 17:00', 'Good Friday', 'lean'),
  ('em', '2020-04-09 16:00', '2020-04-12 17:00', 'Good Friday', 'lean'),
  ('cr', '2020-04-09 16:00', '2020-04-12 17:00', 'Good Friday', 'lean'),
  ('eq', '2020-05-25 12:00', '2020-05-25 17:00', 'Memorial Day', 'lean'),
  ('em', '2020-05-25 12:00', '2020-05-25 17:00', 'Memorial Day', 'lean'),
  ('cr', '2020-05-25 12:00', '2020-05-25 17:00', 'Memorial Day', 'lean'),
  ('eq', '2020-07-03 12:00', '2020-07-05 17:00', 'Independence Day', 'lean'),
  ('em', '2020-07-03 12:00', '2020-07-05 17:00', 'Independence Day', 'lean'),
  ('cr', '2020-07-03 12:00', '2020-07-05 17:00', 'Independence Day', 'lean'),
  ('eq', '2020-09-07 12:00', '2020-09-07 17:00', 'Labor Day', 'lean'),
  ('em', '2020-09-07 12:00', '2020-09-07 17:00', 'Labor Day', 'lean'),
  ('cr', '2020-09-07 12:00', '2020-09-07 17:00', 'Labor Day', 'lean'),
  ('eq', '2020-11-26 12:00', '2020-11-26 17:00', 'Thanksgiving Day', 'lean'),
  ('em', '2020-11-26 12:00', '2020-11-26 17:00', 'Thanksgiving Day', 'lean'),
  ('cr', '2020-11-26 12:00', '2020-11-26 17:00', 'Thanksgiving Day', 'lean'),
  ('eq', '2020-11-27 12:15', '2020-11-29 17:00', 'Day after Thanksgiving', 'lean'),
  ('em', '2020-11-27 12:45', '2020-11-29 17:00', 'Day after Thanksgiving', 'lean'),
  ('cr', '2020-11-27 12:15', '2020-11-29 17:00', 'Day after Thanksgiving', 'lean'),
  ('eq', '2020-12-24 12:15', '2020-12-27 17:00', 'Christmas Day', 'lean'),
  ('em', '2020-12-24 12:45', '2020-12-27 17:00', 'Christmas Day', 'lean'),
  ('cr', '2020-12-24 12:15', '2020-12-27 17:00', 'Christmas Day', 'lean'),
  ('eq', '2020-12-31 16:00', '2021-01-03 17:00', 'New Year''s Day', 'lean'),
  ('em', '2020-12-31 16:00', '2021-01-03 17:00', 'New Year''s Day', 'lean'),
  ('cr', '2020-12-31 16:00', '2021-01-03 17:00', 'New Year''s Day', 'lean'),
  ('eq', '2021-01-18 12:00', '2021-01-18 17:00', 'Martin Luther King Jr. Day', 'lean'),
  ('em', '2021-01-18 12:00', '2021-01-18 17:00', 'Martin Luther King Jr. Day', 'lean'),
  ('cr', '2021-01-18 12:00', '2021-01-18 17:00', 'Martin Luther King Jr. Day', 'lean'),
  ('eq', '2021-02-15 12:00', '2021-02-15 17:00', 'Presidents'' Day', 'lean'),
  ('em', '2021-02-15 12:00', '2021-02-15 17:00', 'Presidents'' Day', 'lean'),
  ('cr', '2021-02-15 12:00', '2021-02-15 17:00', 'Presidents'' Day', 'lean'),
  ('em', '2021-04-01 16:00', '2021-04-04 17:00', 'Good Friday', 'lean'),
  ('eq', '2021-04-02 08:15', '2021-04-04 17:00', 'Good Friday', 'lean'),
  ('cr', '2021-04-02 08:15', '2021-04-04 17:00', 'Good Friday', 'lean'),
  ('eq', '2021-05-31 12:00', '2021-05-31 17:00', 'Memorial Day', 'lean'),
  ('em', '2021-05-31 12:00', '2021-05-31 17:00', 'Memorial Day', 'lean'),
  ('cr', '2021-05-31 12:00', '2021-05-31 17:00', 'Memorial Day', 'lean'),
  ('eq', '2021-07-05 12:00', '2021-07-05 17:00', 'Independence Day', 'lean'),
  ('em', '2021-07-05 12:00', '2021-07-05 17:00', 'Independence Day', 'lean'),
  ('cr', '2021-07-05 12:00', '2021-07-05 17:00', 'Independence Day', 'lean'),
  ('eq', '2021-09-06 12:00', '2021-09-06 17:00', 'Labor Day', 'lean'),
  ('em', '2021-09-06 12:00', '2021-09-06 17:00', 'Labor Day', 'lean'),
  ('cr', '2021-09-06 12:00', '2021-09-06 17:00', 'Labor Day', 'lean'),
  ('eq', '2021-11-25 12:00', '2021-11-25 17:00', 'Thanksgiving Day', 'broker'),
  ('em', '2021-11-25 12:00', '2021-11-25 17:00', 'Thanksgiving Day', 'broker'),
  ('cr', '2021-11-25 12:00', '2021-11-25 17:00', 'Thanksgiving Day', 'lean'),
  ('eq', '2021-11-26 12:15', '2021-11-28 17:00', 'Day after Thanksgiving', 'broker'),
  ('em', '2021-11-26 12:45', '2021-11-28 17:00', 'Day after Thanksgiving', 'broker'),
  ('cr', '2021-11-26 12:45', '2021-11-28 17:00', 'Day after Thanksgiving', 'lean'),
  ('eq', '2021-12-23 16:00', '2021-12-26 17:00', 'Christmas Day', 'lean'),
  ('em', '2021-12-23 16:00', '2021-12-26 17:00', 'Christmas Day', 'lean'),
  ('cr', '2021-12-23 16:00', '2021-12-26 17:00', 'Christmas Day', 'lean'),
  ('eq', '2022-01-17 12:00', '2022-01-17 17:00', 'Martin Luther King Jr. Day', 'broker'),
  ('em', '2022-01-17 13:30', '2022-01-17 17:00', 'Martin Luther King Jr. Day', 'lean'),
  ('eq', '2022-02-21 12:00', '2022-02-21 17:00', 'Presidents'' Day', 'lean'),
  ('em', '2022-02-21 13:30', '2022-02-21 17:00', 'Presidents'' Day', 'lean'),
  ('eq', '2022-04-14 16:00', '2022-04-17 17:00', 'Good Friday', 'lean'),
  ('em', '2022-04-14 16:00', '2022-04-17 17:00', 'Good Friday', 'lean'),
  ('cr', '2022-04-14 16:00', '2022-04-17 17:00', 'Good Friday', 'lean'),
  ('eq', '2022-05-30 12:00', '2022-05-30 17:00', 'Memorial Day', 'lean'),
  ('em', '2022-05-30 13:30', '2022-05-30 17:00', 'Memorial Day', 'lean'),
  ('eq', '2022-06-20 12:00', '2022-06-20 17:00', 'Juneteenth', 'lean'),
  ('em', '2022-06-20 13:30', '2022-06-20 17:00', 'Juneteenth', 'lean'),
  ('eq', '2022-07-04 12:00', '2022-07-04 17:00', 'Independence Day', 'lean'),
  ('em', '2022-07-04 13:30', '2022-07-04 17:00', 'Independence Day', 'lean'),
  ('eq', '2022-09-05 12:00', '2022-09-05 17:00', 'Labor Day', 'lean'),
  ('em', '2022-09-05 13:30', '2022-09-05 17:00', 'Labor Day', 'lean'),
  ('eq', '2022-11-24 12:00', '2022-11-24 17:00', 'Thanksgiving Day', 'broker'),
  ('em', '2022-11-24 13:30', '2022-11-24 17:00', 'Thanksgiving Day', 'broker'),
  ('eq', '2022-11-25 12:15', '2022-11-27 17:00', 'Day after Thanksgiving', 'broker'),
  ('em', '2022-11-25 12:45', '2022-11-27 17:00', 'Day after Thanksgiving', 'lean'),
  ('cr', '2022-11-25 12:45', '2022-11-27 17:00', 'Day after Thanksgiving', 'lean'),
  ('eq', '2022-12-23 16:00', '2022-12-26 17:00', 'Christmas Day', 'lean'),
  ('em', '2022-12-23 16:00', '2022-12-26 17:00', 'Christmas Day', 'lean'),
  ('cr', '2022-12-23 16:00', '2022-12-26 17:00', 'Christmas Day', 'lean'),
  ('eq', '2022-12-30 16:00', '2023-01-02 17:00', 'New Year''s Day', 'lean'),
  ('em', '2022-12-30 16:00', '2023-01-02 17:00', 'New Year''s Day', 'lean'),
  ('cr', '2022-12-30 16:00', '2023-01-02 17:00', 'New Year''s Day', 'lean'),
  ('eq', '2023-01-16 12:00', '2023-01-16 17:00', 'Martin Luther King Jr. Day', 'lean'),
  ('em', '2023-01-16 13:30', '2023-01-16 17:00', 'Martin Luther King Jr. Day', 'lean'),
  ('eq', '2023-02-20 12:00', '2023-02-20 17:00', 'Presidents'' Day', 'lean'),
  ('em', '2023-02-20 13:30', '2023-02-20 17:00', 'Presidents'' Day', 'lean'),
  ('em', '2023-04-06 16:00', '2023-04-09 17:00', 'Good Friday', 'lean'),
  ('eq', '2023-04-07 08:15', '2023-04-09 17:00', 'Good Friday', 'cme'),
  ('cr', '2023-04-07 10:15', '2023-04-09 17:00', 'Good Friday', 'broker'),
  ('eq', '2023-05-29 12:00', '2023-05-29 17:00', 'Memorial Day', 'lean'),
  ('em', '2023-05-29 13:30', '2023-05-29 17:00', 'Memorial Day', 'lean'),
  ('eq', '2023-06-19 12:00', '2023-06-19 17:00', 'Juneteenth', 'lean'),
  ('em', '2023-06-19 13:30', '2023-06-19 17:00', 'Juneteenth', 'lean'),
  ('eq', '2023-07-03 12:15', '2023-07-03 17:00', 'Independence Day eve', 'inferred'),
  ('eq', '2023-07-04 12:00', '2023-07-04 17:00', 'Independence Day', 'lean'),
  ('em', '2023-07-04 13:30', '2023-07-04 17:00', 'Independence Day', 'lean'),
  ('eq', '2023-09-04 12:00', '2023-09-04 17:00', 'Labor Day', 'lean'),
  ('em', '2023-09-04 13:30', '2023-09-04 17:00', 'Labor Day', 'lean'),
  ('eq', '2023-11-23 12:00', '2023-11-23 17:00', 'Thanksgiving Day', 'cme'),
  ('em', '2023-11-23 13:30', '2023-11-23 17:00', 'Thanksgiving Day', 'cme'),
  ('eq', '2023-11-24 12:15', '2023-11-26 17:00', 'Day after Thanksgiving', 'lean'),
  ('em', '2023-11-24 12:45', '2023-11-26 17:00', 'Day after Thanksgiving', 'cme'),
  ('cr', '2023-11-24 12:45', '2023-11-26 17:00', 'Day after Thanksgiving', 'lean'),
  ('eq', '2023-12-22 16:00', '2023-12-25 17:00', 'Christmas Day', 'lean'),
  ('em', '2023-12-22 16:00', '2023-12-25 17:00', 'Christmas Day', 'lean'),
  ('cr', '2023-12-22 16:00', '2023-12-25 17:00', 'Christmas Day', 'lean'),
  ('eq', '2023-12-29 16:00', '2024-01-01 17:00', 'New Year''s Day', 'lean'),
  ('em', '2023-12-29 16:00', '2024-01-01 17:00', 'New Year''s Day', 'lean'),
  ('cr', '2023-12-29 16:00', '2024-01-01 17:00', 'New Year''s Day', 'lean'),
  ('eq', '2024-01-15 12:00', '2024-01-15 17:00', 'Martin Luther King Jr. Day', 'lean'),
  ('em', '2024-01-15 13:30', '2024-01-15 17:00', 'Martin Luther King Jr. Day', 'lean'),
  ('eq', '2024-02-19 12:00', '2024-02-19 17:00', 'Presidents'' Day', 'lean'),
  ('em', '2024-02-19 13:30', '2024-02-19 17:00', 'Presidents'' Day', 'lean'),
  ('eq', '2024-03-28 16:00', '2024-03-31 17:00', 'Good Friday', 'lean'),
  ('em', '2024-03-28 16:00', '2024-03-31 17:00', 'Good Friday', 'lean'),
  ('cr', '2024-03-28 16:00', '2024-03-31 17:00', 'Good Friday', 'lean'),
  ('eq', '2024-05-27 12:00', '2024-05-27 17:00', 'Memorial Day', 'lean'),
  ('em', '2024-05-27 13:30', '2024-05-27 17:00', 'Memorial Day', 'lean'),
  ('eq', '2024-06-19 12:00', '2024-06-19 17:00', 'Juneteenth', 'lean'),
  ('em', '2024-06-19 13:30', '2024-06-19 17:00', 'Juneteenth', 'lean'),
  ('eq', '2024-07-03 12:15', '2024-07-03 17:00', 'Independence Day eve', 'inferred'),
  ('eq', '2024-07-04 12:00', '2024-07-04 17:00', 'Independence Day', 'lean'),
  ('em', '2024-07-04 13:30', '2024-07-04 17:00', 'Independence Day', 'lean'),
  ('eq', '2024-09-02 12:00', '2024-09-02 17:00', 'Labor Day', 'lean'),
  ('em', '2024-09-02 13:30', '2024-09-02 17:00', 'Labor Day', 'lean'),
  ('eq', '2024-11-28 12:00', '2024-11-28 17:00', 'Thanksgiving Day', 'lean'),
  ('em', '2024-11-28 13:30', '2024-11-28 17:00', 'Thanksgiving Day', 'lean'),
  ('eq', '2024-11-29 12:15', '2024-12-01 17:00', 'Day after Thanksgiving', 'lean'),
  ('em', '2024-11-29 12:45', '2024-12-01 17:00', 'Day after Thanksgiving', 'lean'),
  ('cr', '2024-11-29 12:45', '2024-12-01 17:00', 'Day after Thanksgiving', 'lean'),
  ('eq', '2024-12-24 12:15', '2024-12-25 17:00', 'Christmas Day', 'lean'),
  ('em', '2024-12-24 12:45', '2024-12-25 17:00', 'Christmas Day', 'lean'),
  ('cr', '2024-12-24 12:45', '2024-12-25 17:00', 'Christmas Day', 'lean'),
  ('eq', '2024-12-31 16:00', '2025-01-01 17:00', 'New Year''s Day', 'lean'),
  ('em', '2024-12-31 16:00', '2025-01-01 17:00', 'New Year''s Day', 'lean'),
  ('cr', '2024-12-31 16:00', '2025-01-01 17:00', 'New Year''s Day', 'lean'),
  ('eq', '2025-01-09 08:30', '2025-01-09 17:00', 'National Day of Mourning (Jimmy Carter)', 'cme'),
  ('eq', '2025-01-20 12:00', '2025-01-20 17:00', 'Martin Luther King Jr. Day', 'lean'),
  ('em', '2025-01-20 13:30', '2025-01-20 17:00', 'Martin Luther King Jr. Day', 'lean'),
  ('eq', '2025-02-17 12:00', '2025-02-17 17:00', 'Presidents'' Day', 'lean'),
  ('em', '2025-02-17 13:30', '2025-02-17 17:00', 'Presidents'' Day', 'lean'),
  ('eq', '2025-04-17 16:00', '2025-04-20 17:00', 'Good Friday', 'lean'),
  ('em', '2025-04-17 16:00', '2025-04-20 17:00', 'Good Friday', 'lean'),
  ('cr', '2025-04-17 16:00', '2025-04-20 17:00', 'Good Friday', 'lean'),
  ('eq', '2025-05-26 12:00', '2025-05-26 17:00', 'Memorial Day', 'lean'),
  ('em', '2025-05-26 13:30', '2025-05-26 17:00', 'Memorial Day', 'lean'),
  ('eq', '2025-06-19 12:00', '2025-06-19 17:00', 'Juneteenth', 'lean'),
  ('em', '2025-06-19 13:30', '2025-06-19 17:00', 'Juneteenth', 'lean'),
  ('eq', '2025-07-03 12:15', '2025-07-03 17:00', 'Independence Day eve', 'lean'),
  ('eq', '2025-07-04 12:00', '2025-07-06 17:00', 'Independence Day', 'lean'),
  ('em', '2025-07-04 12:00', '2025-07-06 17:00', 'Independence Day', 'lean'),
  ('cr', '2025-07-04 12:00', '2025-07-06 17:00', 'Independence Day', 'lean'),
  ('eq', '2025-09-01 12:00', '2025-09-01 17:00', 'Labor Day', 'lean'),
  ('em', '2025-09-01 13:30', '2025-09-01 17:00', 'Labor Day', 'lean'),
  ('eq', '2025-11-27 12:00', '2025-11-27 17:00', 'Thanksgiving Day', 'lean'),
  ('em', '2025-11-27 13:30', '2025-11-27 17:00', 'Thanksgiving Day', 'lean'),
  ('eq', '2025-11-28 12:15', '2025-11-30 17:00', 'Day after Thanksgiving', 'lean'),
  ('em', '2025-11-28 13:45', '2025-11-30 17:00', 'Day after Thanksgiving', 'lean'),
  ('cr', '2025-11-28 13:45', '2025-11-30 17:00', 'Day after Thanksgiving', 'lean'),
  ('eq', '2025-12-24 12:15', '2025-12-25 17:00', 'Christmas Day', 'lean'),
  ('em', '2025-12-24 12:45', '2025-12-25 17:00', 'Christmas Day', 'lean'),
  ('cr', '2025-12-24 12:45', '2025-12-25 17:00', 'Christmas Day', 'lean'),
  ('eq', '2025-12-31 16:00', '2026-01-01 17:00', 'New Year''s Day', 'lean'),
  ('em', '2025-12-31 16:00', '2026-01-01 17:00', 'New Year''s Day', 'lean'),
  ('cr', '2025-12-31 16:00', '2026-01-01 17:00', 'New Year''s Day', 'lean'),
  ('eq', '2026-01-19 12:00', '2026-01-19 17:00', 'Martin Luther King Jr. Day', 'broker'),
  ('em', '2026-01-19 13:30', '2026-01-19 17:00', 'Martin Luther King Jr. Day', 'lean'),
  ('eq', '2026-02-16 12:00', '2026-02-16 17:00', 'Presidents'' Day', 'lean'),
  ('em', '2026-02-16 13:30', '2026-02-16 17:00', 'Presidents'' Day', 'lean'),
  ('em', '2026-04-02 16:00', '2026-04-05 17:00', 'Good Friday', 'lean'),
  ('eq', '2026-04-03 08:15', '2026-04-05 17:00', 'Good Friday', 'lean'),
  ('cr', '2026-04-03 10:15', '2026-04-05 17:00', 'Good Friday', 'lean'),
  ('eq', '2026-05-25 12:00', '2026-05-25 17:00', 'Memorial Day', 'lean'),
  ('em', '2026-05-25 13:30', '2026-05-25 17:00', 'Memorial Day', 'lean'),
  ('eq', '2026-06-19 12:00', '2026-06-21 17:00', 'Juneteenth', 'lean'),
  ('em', '2026-06-19 12:00', '2026-06-21 17:00', 'Juneteenth', 'lean'),
  ('eq', '2026-07-03 12:00', '2026-07-05 17:00', 'Independence Day', 'lean'),
  ('em', '2026-07-03 12:00', '2026-07-05 17:00', 'Independence Day', 'lean'),
  ('eq', '2026-09-07 12:00', '2026-09-07 17:00', 'Labor Day', 'lean'),
  ('em', '2026-09-07 13:30', '2026-09-07 17:00', 'Labor Day', 'lean'),
  ('eq', '2026-11-26 12:00', '2026-11-26 17:00', 'Thanksgiving Day', 'broker'),
  ('em', '2026-11-26 13:30', '2026-11-26 17:00', 'Thanksgiving Day', 'broker'),
  ('eq', '2026-11-27 12:15', '2026-11-29 17:00', 'Day after Thanksgiving', 'broker'),
  ('em', '2026-11-27 13:45', '2026-11-29 17:00', 'Day after Thanksgiving', 'broker'),
  ('eq', '2026-12-24 12:15', '2026-12-27 17:00', 'Christmas Day', 'lean'),
  ('em', '2026-12-24 12:45', '2026-12-27 17:00', 'Christmas Day', 'lean'),
  ('eq', '2026-12-31 16:00', '2027-01-03 17:00', 'New Year''s Day', 'provisional'),
  ('em', '2026-12-31 16:00', '2027-01-03 17:00', 'New Year''s Day', 'provisional'),
  ('eq', '2027-01-18 12:00', '2027-01-18 17:00', 'Martin Luther King Jr. Day', 'provisional'),
  ('em', '2027-01-18 13:30', '2027-01-18 17:00', 'Martin Luther King Jr. Day', 'provisional'),
  ('eq', '2027-02-15 12:00', '2027-02-15 17:00', 'Presidents'' Day', 'provisional'),
  ('em', '2027-02-15 13:30', '2027-02-15 17:00', 'Presidents'' Day', 'provisional'),
  ('eq', '2027-03-25 16:00', '2027-03-28 17:00', 'Good Friday', 'provisional'),
  ('em', '2027-03-25 16:00', '2027-03-28 17:00', 'Good Friday', 'provisional'),
  ('eq', '2027-05-31 12:00', '2027-05-31 17:00', 'Memorial Day', 'provisional'),
  ('em', '2027-05-31 13:30', '2027-05-31 17:00', 'Memorial Day', 'provisional'),
  ('eq', '2027-06-18 12:00', '2027-06-20 17:00', 'Juneteenth', 'provisional'),
  ('em', '2027-06-18 12:00', '2027-06-20 17:00', 'Juneteenth', 'provisional'),
  ('eq', '2027-07-05 12:00', '2027-07-05 17:00', 'Independence Day', 'provisional'),
  ('em', '2027-07-05 13:30', '2027-07-05 17:00', 'Independence Day', 'provisional'),
  ('eq', '2027-09-06 12:00', '2027-09-06 17:00', 'Labor Day', 'provisional'),
  ('em', '2027-09-06 13:30', '2027-09-06 17:00', 'Labor Day', 'provisional'),
  ('eq', '2027-11-25 12:00', '2027-11-25 17:00', 'Thanksgiving Day', 'provisional'),
  ('em', '2027-11-25 13:30', '2027-11-25 17:00', 'Thanksgiving Day', 'provisional'),
  ('eq', '2027-11-26 12:15', '2027-11-28 17:00', 'Day after Thanksgiving', 'provisional'),
  ('em', '2027-11-26 13:45', '2027-11-28 17:00', 'Day after Thanksgiving', 'provisional'),
  ('eq', '2027-12-23 16:00', '2027-12-26 17:00', 'Christmas Day', 'provisional'),
  ('em', '2027-12-23 16:00', '2027-12-26 17:00', 'Christmas Day', 'provisional')
)
insert into session_holiday (profile_id, ts_close, ts_reopen, name, verification)
select g.profile_id,
       h.close_ct::timestamp at time zone 'America/Chicago',
       h.reopen_ct::timestamp at time zone 'America/Chicago',
       h.name,
       h.verification
from h
join (values ('eq', 'cme-equity-index'), ('em', 'cme-metals'), ('em', 'cme-energy'),
             ('cr', 'cme-crypto')) g (grp, profile_id) using (grp);

-- Instruments: the continuous series carry the profile; per-contract instruments
-- (kind future) take it from their continuous series through futures_contract.
update instrument
set session_profile_id = case symbol
  when 'BTC' then 'cme-crypto'
  when 'MBT' then 'cme-crypto'
  when 'ES' then 'cme-equity-index'
  when 'NQ' then 'cme-equity-index'
  when 'GC' then 'cme-metals'
  when 'CL' then 'cme-energy'
end
where venue = 'cme' and kind = 'continuous' and symbol in ('BTC', 'MBT', 'ES', 'NQ', 'GC', 'CL');
