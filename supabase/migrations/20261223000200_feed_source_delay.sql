-- How late a feed's source is (#80). Databento's pay-as-you-go data ends about 8 hours before now,
-- so a CME feed is judged against the end of what the source offers, not against the clock.
alter table feed_status
  add column source_delay interval check (source_delay >= interval '0');

comment on column feed_status.source_delay is
  'How long before now the source''s data ended when the newest bar arrived; null for exchange feeds.';
