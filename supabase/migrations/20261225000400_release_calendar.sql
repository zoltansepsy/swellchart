-- The US release calendar (#113): when the Fed's statements, the CPI and the jobs report are due. Shared context, never
-- a signal. The worker writes it from the official schedule pages, the API reads it; browsers do not.

-- Mirrored in swellchart/domain.py (ReleaseEvent, ContextSourceError).
create table release_event (
  event text not null
    constraint release_event_known check (event in ('fomc_statement', 'cpi', 'jobs_report')),
  ts timestamptz not null check (isfinite(ts)),   -- when it is due
  primary key (event, ts)
);

-- One row per schedule page, from its first try on.
create table release_source (
  event text primary key
    constraint release_source_event_known check (event in ('fomc_statement', 'cpi', 'jobs_report')),
  tried_at timestamptz not null,
  read_at timestamptz,                            -- the last time the page could be read
  error text                                      -- why the last try failed; null: it worked
    constraint release_source_error_known check (error in ('refused', 'unreachable', 'changed')),
  by_hand boolean not null default false,         -- the dates were last read from a saved page
  constraint release_source_state_check check (read_at is not null or error is not null)
);

alter table release_event enable row level security;
alter table release_source enable row level security;
revoke all on release_event, release_source from anon, authenticated;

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
     from (select unnest(known) as t union select 'release_heads_up') as types)
  );
end $$;

-- A member is told of each release once. Mirrored in swellchart/domain.py (AlertType.RELEASE_HEADS_UP).
create unique index alert_release_once_idx on alert (user_id, dedupe_key)
  where type = 'release_heads_up';
