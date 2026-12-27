-- The source `tree` in the news tables: its checks, what is never changed, and access (run with `supabase test db`).
begin;
create extension if not exists pgtap with schema extensions;
select plan(29);

-- A valid Tree headline, and copies of it that differ in one thing.
create function pg_temp.headline(change jsonb default '{}') returns text language sql as $f$
  with v as (
    select jsonb_build_object(
      'source', 'tree', 'item_key', 't1', 'link', 'https://x.com/example/status/1', 'about', '["crypto"]'::jsonb,
      'kind', 'post', 'author', 'example', 'relayed_at', '2026-12-25T11:59:59Z', 'held_back', null,
      'repeat_of', null) || change as j
  )
  select format(
    'insert into news_headline (source, item_key, title, link, received_at, seen_after, live, listed_at, about, '
    'topic, kind, author, relayed_at, held_back, repeat_of) values (%L, %L, ''An invented post'', %L, '
    '''2026-12-25T12:00:00Z'', ''2026-12-25T11:59:00Z'', true, ''2026-12-25T12:00:00Z'', %L, ''other'', '
    '%L, %L, %L, %L, %L)',
    j->>'source', j->>'item_key', j->>'link',
    array(select jsonb_array_elements_text(j->'about')),
    j->>'kind', j->>'author', j->>'relayed_at', j->>'held_back', j->>'repeat_of')
  from v
$f$;

select lives_ok(pg_temp.headline(), 'a Tree headline inserts');
select lives_ok($$
  insert into news_source (source, tried_at, read_at, next_try_at) values ('tree', now(), now(), now())
$$, 'a Tree source state inserts');
select lives_ok($$
  insert into news_headline (source, item_key, title, link, received_at, live, listed_at, topic)
  values ('sec', 'k1', 'A title', 'https://sec.gov/a', now(), false, now(), 'other')
$$, 'a headline inserts without naming the new columns');
select results_eq(
  $$select kind, author, relayed_at, held_back, repeat_of from news_headline where source = 'sec'$$,
  $$values (null::text, null::text, null::timestamptz, null::text, null::bigint)$$,
  'the new columns are empty by default');

select throws_ok(pg_temp.headline('{"item_key": "t2", "source": "nobody"}'), '23514', null, 'an unknown source');
select throws_ok(pg_temp.headline('{"item_key": "t2", "kind": "rumour"}'), '23514', null, 'an unknown kind');
select throws_ok(pg_temp.headline('{"item_key": "t2", "author": "no spaces"}'), '23514', null,
  'an author that is no handle');
select throws_ok(pg_temp.headline('{"item_key": "t2", "held_back": "mood", "about": []}'), '23514', null,
  'an unknown reason');
select throws_ok(pg_temp.headline('{"item_key": "t2", "held_back": "words"}'), '23514', null,
  'held back with a subject');
select lives_ok(pg_temp.headline('{"item_key": "t2", "held_back": "words", "about": []}'), 'held back without one');
select lives_ok(pg_temp.headline('{"item_key": "t3", "link": null, "kind": "unknown", "author": null}'),
  'a Tree item without a link');
select throws_ok($$
  insert into news_headline (source, item_key, title, received_at, live, listed_at, topic)
  values ('sec', 'k2', 'A title', now(), false, now(), 'other')
$$, '23514', null, 'every other source needs a link');
select throws_ok(pg_temp.headline('{"item_key": "t4", "link": "javascript:alert(1)"}'), '23514', null,
  'a javascript link');

-- What was received stays; `held_back` and the labels may be recomputed.
select throws_ok($$update news_headline set kind = 'article' where item_key = 't1'$$, '23001', null,
  'kind is never changed');
select throws_ok($$update news_headline set author = 'other' where item_key = 't1'$$, '23001', null,
  'author is never changed');
select throws_ok($$update news_headline set relayed_at = now() where item_key = 't1'$$, '23001', null,
  'relayed_at is never changed');
select throws_ok($$update news_headline set repeat_of = 1 where item_key = 't1'$$, '23001', null,
  'repeat_of is never changed');
select throws_ok($$update news_headline set title = 'Other words' where item_key = 't1'$$, '23001', null,
  'the title is never changed');
select throws_ok($$update news_headline set link = null where item_key = 't1'$$, '23001', null,
  'the link is never taken away');
select lives_ok($$update news_headline set held_back = null, about = array['bitcoin'] where item_key = 't2'$$,
  'held_back may be taken back');
select lives_ok($$update news_headline set held_back = 'account', about = '{}' where item_key = 't2'$$,
  'and set again');
select lives_ok($$delete from news_headline where source = 'tree'$$, 'Tree headlines can be deleted');

select has_index('public', 'news_headline', 'news_headline_marks_idx', 'the index for chart marks');

select ok(
  (select bool_and(relrowsecurity) from pg_class
    where oid in ('public.news_source'::regclass, 'public.news_headline'::regclass)),
  'row level security stays on');
select is_empty(
  $$select 1 from pg_policies where schemaname = 'public' and tablename in ('news_source', 'news_headline')$$,
  'no policy lets a browser role in');
select is_empty(
  $$select 1 from information_schema.column_privileges
    where table_schema = 'public' and table_name in ('news_source', 'news_headline')
      and grantee in ('anon', 'authenticated')$$,
  'browser roles have no grant on any column, the new ones included');
set local role authenticated;
select throws_ok($$select kind, author from news_headline$$, '42501', null, 'a member cannot read the table');
select throws_ok($$update news_headline set held_back = null$$, '42501', null, 'or change it');
set local role anon;
select throws_ok($$select * from news_headline$$, '42501', null, 'nor can a visitor');
reset role;

select * from finish();
rollback;
