-- News headlines: what the database itself guarantees (run with `supabase test db`).
begin;
create extension if not exists pgtap with schema extensions;
select plan(20);

select ok(
  (select bool_and(relrowsecurity) from pg_class
    where oid in ('public.news_source'::regclass, 'public.news_headline'::regclass)),
  'row level security is on for the news tables');
select is_empty(
  $$select 1 from information_schema.role_table_grants
    where table_schema = 'public' and table_name in ('news_source', 'news_headline')
      and grantee in ('anon', 'authenticated')$$,
  'browsers have no grants on the news tables');

-- A valid headline, and copies of it that differ in one thing.
create function pg_temp.headline(change jsonb default '{}') returns text language sql as $f$
  with v as (
    select jsonb_build_object(
      'source', 'sec', 'item_key', 'k1', 'version', 1, 'title', 'A title',
      'link', 'https://sec.gov/a', 'received_at', '2026-12-25T12:00:00Z',
      'seen_after', '2026-12-25T11:55:00Z', 'live', true, 'listed_at', '2026-12-25T12:00:00Z',
      'about', '["crypto"]'::jsonb, 'topic', 'regulation') || change as j
  )
  select format(
    'insert into news_headline (source, item_key, version, title, summary, link, received_at, seen_after, '
    'live, listed_at, about, topic, story_id) values (%L, %L, %L, %L, %L, %L, %L, %L, %L, %L, %L, %L, %L)',
    j->>'source', j->>'item_key', j->>'version', j->>'title', j->>'summary', j->>'link', j->>'received_at',
    j->>'seen_after', j->>'live', j->>'listed_at',
    (select array_agg(a) from jsonb_array_elements_text(j->'about') a), j->>'topic', j->>'story_id')
  from v
$f$;

select lives_ok(pg_temp.headline(), 'a valid headline inserts');
select lives_ok($$
  insert into news_source (source, tried_at, read_at, next_try_at)
  values ('sec', now(), now(), now())
$$, 'a valid source state inserts');

select throws_ok(pg_temp.headline('{"item_key": "k2", "source": "nobody"}'), '23514', null, 'an unknown source');
select throws_ok(pg_temp.headline('{"item_key": "k2", "topic": "gossip"}'), '23514', null, 'an unknown topic');
select throws_ok(pg_temp.headline('{"item_key": "k2", "about": ["gold"]}'), '23514', null, 'an unknown subject');
select throws_ok(pg_temp.headline('{"item_key": "k2", "link": "javascript:alert(1)"}'), '23514', null,
  'a javascript link');
select throws_ok(pg_temp.headline('{"item_key": "k2", "title": ""}'), '23514', null, 'an empty title');
select throws_ok(pg_temp.headline(jsonb_build_object('item_key', 'k2', 'title', repeat('x', 301))), '23514', null,
  'a long title');
select throws_ok(pg_temp.headline('{"item_key": "k2", "seen_after": null}'), '23514', null,
  'live without a read before it');
select throws_ok(pg_temp.headline('{"item_key": "k2", "listed_at": "2026-12-25T11:00:00Z"}'), '23514', null,
  'live but not listed at receipt');
select throws_ok(pg_temp.headline('{"version": 2, "title": "Another"}'), '23514', null,
  'a second version without a story');
select throws_ok($$
  insert into news_source (source, tried_at, next_try_at, error, failures)
  values ('fed', now(), now(), 'refused', 0)
$$, '23514', null, 'an error without a failure count');
select throws_ok($$
  insert into news_source (source, tried_at, next_try_at) values ('fed', now(), now())
$$, '23514', null, 'neither read nor failed');
select throws_ok($$
  insert into news_source (source, tried_at, next_try_at, error, failures)
  values ('fed', now(), now(), 'gone', 1)
$$, '23514', null, 'an unknown error');
select throws_ok(
  pg_temp.headline(jsonb_build_object('version', 2,
    'story_id', (select id from news_headline where item_key = 'k1'))),
  '23505', null, 'the same title twice');

select throws_ok($$update news_headline set received_at = now()$$, '23001', null,
  'a stored headline is never changed');
select throws_ok($$update news_headline set live = live$$, '23001', null, 'not even to the same value');
select lives_ok($$delete from news_headline$$, 'a headline can be deleted');

select * from finish();
rollback;
