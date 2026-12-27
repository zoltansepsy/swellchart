-- An eighth news source, `tree` (#140): posts and headlines pushed by Tree News. Schema only: nothing is connected yet.
-- Additive: code that does not know it runs as before, and no new code needs it before it is applied.
-- Row level security and the revoked grants of the news tables stay as they are.

-- Mirrored in swellchart/domain.py (NewsSource).
alter table news_source
  drop constraint news_source_known,
  add constraint news_source_known check
    (source in ('coindesk', 'defiant', 'fed', 'bea', 'sec', 'cftc', 'coinbase_status', 'tree'));
alter table news_headline
  drop constraint news_headline_source_known,
  add constraint news_headline_source_known check
    (source in ('coindesk', 'defiant', 'fed', 'bea', 'sec', 'cftc', 'coinbase_status', 'tree'));

-- Empty for every source but `tree`.
alter table news_headline
  add column kind text,
  add column author text,            -- a post's handle, taken from its link, not the display name
  add column relayed_at timestamptz, -- the relaying service's own time
  add column held_back text,         -- why it is not shown; null: not held back
  -- The earlier item with exactly the same text. No foreign key: that one may be deleted first.
  add column repeat_of bigint,
  add constraint news_headline_kind_known check (kind in ('post', 'article', 'notice', 'government', 'unknown')),
  add constraint news_headline_author_form check (author ~ '^[A-Za-z0-9_]{1,50}$'),
  add constraint news_headline_held_back_known check
    (held_back in ('account', 'reply', 'repost', 'thread', 'repeat', 'words', 'outlet', 'kind')),
  -- "Shown" is having a subject, so a held back row has none.
  add constraint news_headline_held_back_hidden check (held_back is null or cardinality(about) = 0);

-- A Tree item may have no address that is safe to open; every other headline still has one.
alter table news_headline
  alter column link drop not null,
  add constraint news_headline_link_present check (source = 'tree' or link is not null);

-- As before, with the new columns. `held_back` is left out: it is a label, derived by rules that may change.
drop trigger news_headline_keep on news_headline;
create trigger news_headline_keep before update on news_headline
  for each row when (
    (old.id, old.source, old.item_key, old.version, old.title, old.summary, old.link, old.published_at,
      old.received_at, old.seen_after, old.live, old.listed_at, old.kind, old.author, old.relayed_at, old.repeat_of)
    is distinct from
    (new.id, new.source, new.item_key, new.version, new.title, new.summary, new.link, new.published_at,
      new.received_at, new.seen_after, new.live, new.listed_at, new.kind, new.author, new.relayed_at, new.repeat_of))
  execute function private.keep_news_headline();

-- For chart marks: relevant rows that were received live, by when they arrived.
create index news_headline_marks_idx on news_headline (received_at desc, id desc)
  where live and cardinality(about) > 0;
