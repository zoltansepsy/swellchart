-- News alerts (#114): a Telegram message about a headline on a topic the member asked for. Off unless switched on.

-- One more alert type. Added to the list as it is, not written out: another change may add its own type before or
-- after this one. Mirrored in swellchart/domain.py (AlertType).
do $$
declare
  known text[];
begin
  select array_agg(m[1]) into known
  from pg_constraint c
  cross join lateral regexp_matches(pg_get_constraintdef(c.oid), '''([a-z0-9_]+)''', 'g') as m
  where c.conname = 'alert_type_known' and c.conrelid = 'public.alert'::regclass;
  if known is null then
    raise exception 'the constraint alert_type_known was not found';
  end if;
  alter table alert drop constraint alert_type_known;
  execute format(
    'alter table alert add constraint alert_type_known check (type in (%s))',
    (select string_agg(quote_literal(t), ', ' order by t)
     from (select unnest(known) as t union select 'news') as types)
  );
end $$;

-- A member is told of each headline once: the key is the item's, whatever is edited later. Mirrored in
-- swellchart/domain.py (AlertType.NEWS).
create unique index alert_news_once_idx on alert (user_id, dedupe_key)
  where type = 'news';
