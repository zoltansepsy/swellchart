-- Whether the fast news source is in use (#140): the worker writes it, so that the news list can say "not in use"
-- apart from "never connected". Additive: code that does not know the column runs as before. Row level security and
-- the revoked grants stay as they are.

alter table news_source
  add column switched_off boolean not null default false,
  -- Mirrored in swellchart/news/model.py (SourceState): only `tree` is ever switched off.
  add constraint news_source_switched_off_tree check (not switched_off or source = 'tree'),
  -- A row that only says "switched off" has been neither read nor failed.
  drop constraint news_source_read_or_failed,
  add constraint news_source_read_or_failed check (read_at is not null or error is not null or switched_off);
