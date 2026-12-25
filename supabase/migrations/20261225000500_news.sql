-- News headlines (#114): what the feeds said and when it reached us. Shared, not personal. RLS on, nothing granted to browser
-- roles; the API and the worker connect directly. Headline, link, times and the feed's own short summary: never article text.

-- One row per source: how reading it goes.
create table news_source (
  source text primary key,
  tried_at timestamptz not null,
  read_at timestamptz,               -- the last good answer, "not modified" included
  next_try_at timestamptz not null,
  error text,                        -- why the last try failed; null: it did not
  error_note text check (char_length(error_note) between 1 and 200),
  failures integer not null default 0 check (failures >= 0),  -- in a row
  etag text check (char_length(etag) between 1 and 300),
  last_modified text check (char_length(last_modified) between 1 and 100),
  -- Mirrored in swellchart/domain.py (NewsSource).
  constraint news_source_known check
    (source in ('coindesk', 'defiant', 'fed', 'bea', 'sec', 'cftc', 'coinbase_status')),
  -- Mirrored in swellchart/domain.py (ContextSourceError).
  constraint news_source_error_known check (error in ('refused', 'unreachable', 'changed')),
  constraint news_source_error_counts check ((error is null) = (failures = 0)),
  constraint news_source_read_or_failed check (read_at is not null or error is not null)
);

-- One row per version of a headline. An edited headline is a new row beside the first.
create table news_headline (
  id bigint generated always as identity primary key,
  source text not null,
  item_key text not null check (char_length(item_key) between 1 and 200),  -- the feed's own id, else the link
  version smallint not null default 1 check (version between 1 and 20),
  title text not null check (char_length(title) between 1 and 300),
  summary text check (char_length(summary) between 1 and 300),
  link text not null check (char_length(link) <= 2000 and link ~ '^https?://[^[:space:]]+$'),
  published_at timestamptz,          -- as the feed gave it, in UTC; null: missing or unreadable
  received_at timestamptz not null,  -- when the worker had read the answer that held it
  seen_after timestamptz,            -- the good answer before that one; null: the first one, so not received live
  live boolean not null,             -- received as it came out: not from a first read, not old
  listed_at timestamptz not null,    -- its place in lists: received_at when live, else when it was published
  about text[] not null default '{}',
  topic text not null,
  story_id bigint references news_headline (id),  -- the story's first headline; null: this one
  constraint news_headline_version_key unique (source, item_key, version),
  -- Mirrored in swellchart/domain.py (NewsSource, NewsTopic, NewsAbout).
  constraint news_headline_source_known check
    (source in ('coindesk', 'defiant', 'fed', 'bea', 'sec', 'cftc', 'coinbase_status')),
  constraint news_headline_topic_known check
    (topic in ('hack_outage', 'etf', 'regulation', 'macro', 'exchange', 'other')),
  constraint news_headline_about_known check (about <@ array['bitcoin', 'ether', 'crypto', 'us_macro']),
  constraint news_headline_seen_before check (seen_after <= received_at),
  constraint news_headline_live_was_awaited check (not live or seen_after is not null),
  constraint news_headline_listed check (listed_at <= received_at and (not live or listed_at = received_at)),
  constraint news_headline_edit_has_a_story check (version = 1 or story_id is not null)
);
create index news_headline_list_idx on news_headline (listed_at desc, id desc) where story_id is null;
create index news_headline_story_idx on news_headline ((coalesce(story_id, id)));
-- For the foreign key: without it each deleted headline would scan the whole table.
create index news_headline_story_fk_idx on news_headline (story_id) where story_id is not null;
create index news_headline_source_idx on news_headline (source, listed_at desc);

-- What was received, and when, is what a later study rests on: no code path can change it. The labels (about, topic) and
-- the story are derived from it and may be recomputed. Deleting stays possible: a site may ask for it.
create function private.keep_news_headline() returns trigger
language plpgsql set search_path = '' as $$
begin
  raise exception 'what a headline said and when is never changed' using errcode = 'restrict_violation';
end $$;
revoke all on function private.keep_news_headline() from public;
create trigger news_headline_keep before update on news_headline
  for each row when (
    (old.id, old.source, old.item_key, old.version, old.title, old.summary, old.link, old.published_at,
      old.received_at, old.seen_after, old.live, old.listed_at)
    is distinct from
    (new.id, new.source, new.item_key, new.version, new.title, new.summary, new.link, new.published_at,
      new.received_at, new.seen_after, new.live, new.listed_at))
  execute function private.keep_news_headline();

alter table news_source enable row level security;
alter table news_headline enable row level security;
revoke all on news_source, news_headline from anon, authenticated;
