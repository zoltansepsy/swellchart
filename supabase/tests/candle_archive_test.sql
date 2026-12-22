-- The 1m archive tables (run with `supabase test db`).
begin;
create extension if not exists pgtap with schema extensions;
select plan(20);

select ok(
  (select bool_and(relrowsecurity) from pg_class
    where oid in ('public.candle_archive'::regclass, 'public.candle_compaction'::regclass)),
  'row level security is on for the archive tables'
);

select is_empty(
  $$select 1 from information_schema.role_table_grants
    where table_schema = 'public' and table_name in ('candle_archive', 'candle_compaction')
      and grantee in ('anon', 'authenticated')$$,
  'browsers have no grants on the archive tables'
);

select lives_ok(
  $$insert into candle_archive (instrument_id, month, object_path, row_count, first_ts, last_ts,
      byte_size, file_sha256, content_sha256, verified_at)
    select id, '2026-09-01',
      '1m/BTCUSDT@binance-spot/2026/2026-09.0123456789abcdef.parquet', 43200,
      '2026-09-01 00:00+00', '2026-09-30 23:59+00', 1000, repeat('a', 64),
      '0123456789abcdef' || repeat('0', 48), now()
    from instrument where key = 'BTCUSDT@binance-spot'$$,
  'a valid archive row inserts'
);

-- The checks run in the session time zone of the connection; months are UTC.
set local timezone = 'America/Chicago';

select lives_ok(
  $$update candle_archive set first_ts = '2026-09-01 00:00+00'$$,
  'a first minute at the start of the month in UTC is inside it'
);

select throws_ok(
  $$update candle_archive set first_ts = '2026-08-31 23:59+00'$$, '23514', null,
  'a first minute before the month in UTC is refused'
);

select throws_ok(
  $$update candle_archive set last_ts = '2026-10-01 00:00+00'$$, '23514', null,
  'a last minute at the next month''s start is refused'
);

select throws_ok(
  $$update candle_archive set first_ts = '2026-09-01 00:00:30+00'$$, '23514', null,
  'a first minute is a whole minute'
);

select throws_ok(
  $$update candle_archive set file_sha256 = repeat('A', 64)$$, '23514', null,
  'a checksum is lowercase hex'
);

select throws_ok(
  $$update candle_archive set content_sha256 = repeat('0', 63)$$, '23514', null,
  'a checksum has 64 digits'
);

select throws_ok(
  $$update candle_archive set object_path =
      '1m/BTCUSDT@binance-spot/2026/2026-10.0123456789abcdef.parquet'$$, '23514', null,
  'the path month matches the month'
);

select throws_ok(
  $$update candle_archive set object_path =
      '1m/BTCUSDT@binance-spot/2026/2026-09.fedcba9876543210.parquet'$$, '23514', null,
  'the path hash is the start of the rows checksum'
);

select throws_ok(
  $$update candle_archive set row_count = 0$$, '23514', null, 'a month has rows'
);

select throws_ok(
  $$update candle_archive set deleted_before = '2026-09-01 00:00+00'$$, '23514', null,
  'deleted_before is after the start of the month'
);

select throws_ok(
  $$update candle_archive set deleted_before = '2026-10-01 00:00:01+00'$$, '23514', null,
  'deleted_before is at most the start of the next month'
);

select lives_ok(
  $$update candle_archive set deleted_before = '2026-10-01 00:00+00'$$,
  'a fully deleted month has deleted_before at the next month''s start'
);

select throws_ok(
  $$insert into candle_archive (instrument_id, month, object_path, row_count, first_ts, last_ts,
      byte_size, file_sha256, content_sha256, verified_at)
    values (-1, '2026-09-01',
      '1m/BTCUSDT@binance-spot/2026/2026-09.fedcba9876543210.parquet', 1,
      '2026-09-01 00:00+00', '2026-09-01 00:00+00', 1, repeat('a', 64),
      'fedcba9876543210' || repeat('0', 48), now())$$,
  '23503', null, 'the instrument must exist'
);

select throws_ok(
  $$insert into candle_archive (instrument_id, month, object_path, row_count, first_ts, last_ts,
      byte_size, file_sha256, content_sha256, verified_at)
    select id, '2026-10-01',
      '1m/BTCUSDT@binance-spot/2026/2026-09.0123456789abcdef.parquet', 1,
      '2026-10-01 00:00+00', '2026-10-01 00:00+00', 1, repeat('a', 64),
      '0123456789abcdef' || repeat('0', 48), now()
    from instrument where key = 'BTCUSDT@binance-spot'$$,
  '23514', null, 'a path whose month differs from the row month is refused'
);

select throws_ok(
  $$insert into candle_archive (instrument_id, month, object_path, row_count, first_ts, last_ts,
      byte_size, file_sha256, content_sha256, verified_at)
    select id, '2026-09-01',
      '1m/BTCUSDT@binance-spot/2026/2026-09.0123456789abcdef.parquet', 1,
      '2026-09-01 00:00+00', '2026-09-01 00:00+00', 1, repeat('a', 64),
      '0123456789abcdef' || repeat('0', 48), now()
    from instrument where key = 'BTCUSDT@binance-spot'$$,
  '23505', null, 'one row per instrument and month (and one object per path)'
);

select lives_ok(
  $$insert into candle_compaction (month, deleted_at) values ('2026-09-01', now())$$,
  'a compaction row inserts'
);

select throws_ok(
  $$insert into candle_compaction (month, deleted_at) values ('2026-09-02', now())$$,
  '23514', null, 'a compaction month is the first of the month'
);

select * from finish();
rollback;
