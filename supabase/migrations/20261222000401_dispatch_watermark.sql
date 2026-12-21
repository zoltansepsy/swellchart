-- The newest bar close the worker's dispatcher ran the pipeline for, per instrument and timeframe.
-- After a restart or a failed run the worker queues each newest closed bar newer than this.
create table dispatch_watermark (
  instrument_id bigint not null references instrument (id),
  tf text not null check (tf in ('1m', '15m', '1h', '4h', '1d', '1w', '1d_session')),
  as_of timestamptz not null,
  updated_at timestamptz not null default now(),
  primary key (instrument_id, tf)
);

alter table dispatch_watermark enable row level security;
revoke all on dispatch_watermark from anon, authenticated;
