-- The 1m Parquet archive (spec: Data layer › Storage; #11). The last 90 days of 1m bars stay in
-- `candle`; every 1m bar is also kept as monthly Parquet files in the private Storage bucket
-- `candles-archive`. The worker writes both tables with the service connection; browsers read
-- neither.

-- One verified file per instrument and UTC calendar month. A row exists only after its object was
-- uploaded, downloaded back and checked. A changed month gets a new object (the path carries the
-- rows checksum) and the row moves to it.
create table candle_archive (
  instrument_id bigint not null references instrument (id),
  month date not null check (extract(day from month) = 1),
  -- Within the bucket: 1m/<instrument key>/<yyyy>/<yyyy-mm>.<first 16 hex of content_sha256>.parquet
  object_path text not null unique
    check (object_path ~ '^1m/[A-Za-z0-9._@-]+/[0-9]{4}/[0-9]{4}-[0-9]{2}\.[0-9a-f]{16}\.parquet$'),
  row_count integer not null check (row_count > 0),
  first_ts timestamptz not null,
  last_ts timestamptz not null,
  byte_size bigint not null check (byte_size > 0),
  -- sha256 of the stored bytes, and of the rows in canonical form (swellchart.data.archive).
  file_sha256 text not null check (file_sha256 ~ '^[0-9a-f]{64}$'),
  content_sha256 text not null check (content_sha256 ~ '^[0-9a-f]{64}$'),
  verified_at timestamptz not null,
  -- 1m rows of this month before this time were deleted from `candle`; null: none yet.
  deleted_before timestamptz,
  updated_at timestamptz not null default now(),
  primary key (instrument_id, month),
  check (first_ts <= last_ts),
  check (first_ts >= month::timestamp at time zone 'UTC'),
  check (last_ts < (month + interval '1 month') at time zone 'UTC'),
  -- Whole minutes only (epoch arithmetic, so the session time zone does not matter).
  check (mod(extract(epoch from first_ts), 60) = 0 and mod(extract(epoch from last_ts), 60) = 0),
  check (deleted_before is null
    or (deleted_before > month::timestamp at time zone 'UTC'
        and deleted_before <= (month + interval '1 month') at time zone 'UTC')),
  check (substring(object_path from '/([0-9]{4}-[0-9]{2})\.') = to_char(month, 'YYYY-MM')),
  check (substring(object_path from '\.([0-9a-f]{16})\.parquet$') = left(content_sha256, 16))
);

-- Monthly candle partitions the retention job deleted 1m rows from, and when each was last
-- rewritten (VACUUM FULL), so the freed space returns to the disk: a past month's partition never
-- receives new 1m rows that could reuse it.
create table candle_compaction (
  month date primary key check (extract(day from month) = 1),
  deleted_at timestamptz not null,
  compacted_at timestamptz
);

alter table candle_archive enable row level security;
alter table candle_compaction enable row level security;
revoke all on candle_archive, candle_compaction from anon, authenticated;
