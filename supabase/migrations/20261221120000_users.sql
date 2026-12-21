-- Users and access (spec: Users and access).
--
-- Swellchart serves a small invite-only group: the admin (the owner) and the traders they invite.
-- Market analysis is shared; trading data belongs to one user. Every per-user table carries
-- user_id and cascades when the user is removed.
--
-- Columns are added as NOT NULL without defaults: these tables hold no rows before M6, so the
-- migration fails loudly instead of guessing an owner if that ever changes.

-- Members ----------------------------------------------------------------------------------------

create table private.app_user (
  user_id uuid primary key references auth.users (id) on delete cascade,
  role text not null default 'trader' check (role in ('admin', 'trader')),
  display_name text,
  -- Set when an admin creates or resets the account with a one-time password; cleared once the
  -- user has chosen their own. The API refuses everything but /me until then, and Realtime too.
  must_change_password boolean not null default true,
  -- sha256 of auth.users.encrypted_password while the one-time password is in use. The API clears
  -- must_change_password only once the stored hash differs, so the password must really change.
  one_time_password_digest bytea,
  created_at timestamptz not null default now(),
  -- Without a digest there would be nothing to compare, and the account would unlock unchanged.
  constraint app_user_one_time_password_has_digest
    check (not must_change_password or one_time_password_digest is not null)
);

alter table private.app_user enable row level security;
revoke all on private.app_user from anon, authenticated;

-- The single owner of the first schema becomes the first admin.
insert into private.app_user (user_id, role, must_change_password)
  select user_id, 'admin', false from private.app_owner;

drop policy "owner reads events" on event;
drop function private.is_owner();
drop table private.app_owner;

-- Whether a Supabase session still exists. A reset or sign-out deletes sessions, and their access
-- tokens must stop working at once, not when they expire. The API calls this on every request.
create function private.session_active(p_user_id uuid, p_session_id uuid) returns boolean
  language sql stable security definer set search_path = ''
as $$
  select exists (
    select 1 from auth.sessions s
    where s.id = p_session_id and s.user_id = p_user_id
      and (s.not_after is null or s.not_after > now())
  );
$$;

revoke all on function private.session_active(uuid, uuid) from public;

-- A member who has replaced their one-time password, on a session that still exists.
create function private.is_member() returns boolean
  language sql stable security definer set search_path = ''
as $$
  select exists (
    select 1 from private.app_user m
    where m.user_id = (select auth.uid())
      and not m.must_change_password
      and private.session_active(m.user_id, ((select auth.jwt()) ->> 'session_id')::uuid)
  );
$$;

revoke all on function private.is_member() from public;
grant execute on function private.is_member() to authenticated;

-- The API's membership updates live here, next to the table, so the SQL tests exercise them.

-- Only ever compared: it tells whether the password is still the one-time password.
create function private.password_digest(encrypted_password text) returns bytea
  language sql immutable set search_path = ''
as $$
  select sha256(convert_to(encrypted_password, 'UTF8'));
$$;

-- Adds a Supabase user as a member. Returns null when there is no such user.
create function private.add_member(
  p_user_id uuid, p_role text, p_display_name text, p_must_change_password boolean
) returns boolean
  language sql set search_path = ''
as $$
  insert into private.app_user
    (user_id, role, display_name, must_change_password, one_time_password_digest)
  select u.id, p_role, p_display_name, p_must_change_password,
    case when p_must_change_password then private.password_digest(u.encrypted_password) end
  from auth.users u
  where u.id = p_user_id
  returning true;
$$;

-- After an invite or reset: the current password is a one-time password.
create function private.require_password_change(p_user_id uuid) returns void
  language sql set search_path = ''
as $$
  update private.app_user m
  set must_change_password = true,
    one_time_password_digest = private.password_digest(u.encrypted_password)
  from auth.users u
  where m.user_id = p_user_id and u.id = m.user_id;
$$;

-- Unlocks the account only if the stored password hash is no longer the one-time password's.
-- Supabase refuses to set the same password again, so a new hash means a new password.
-- Returns true when the member may use the app, null otherwise.
create function private.confirm_password_changed(p_user_id uuid) returns boolean
  language sql set search_path = ''
as $$
  update private.app_user m
  set must_change_password = false, one_time_password_digest = null
  from auth.users u
  where m.user_id = p_user_id and u.id = m.user_id
    and (not m.must_change_password
      or private.password_digest(u.encrypted_password) is distinct from m.one_time_password_digest)
  returning true;
$$;

revoke all on function private.password_digest(text) from public;
revoke all on function private.add_member(uuid, text, text, boolean) from public;
revoke all on function private.require_password_change(uuid) from public;
revoke all on function private.confirm_password_changed(uuid) from public;

-- Settings ---------------------------------------------------------------------------------------

-- Shared analysis settings (one row, admin only). Defaults live in swellchart.settings.
alter table settings rename to analysis_settings;

-- Personal settings: risk, plan filters, fees, alerts. Defaults live in swellchart.settings.
create table user_settings (
  user_id uuid primary key references private.app_user (user_id) on delete cascade,
  data jsonb not null default '{}',
  updated_at timestamptz not null default now()
);

-- Settings saved before this split held personal sections in the shared row. They move to the
-- first admin's own settings, so the shared row keeps only analysis keys (the API rejects others).
do $$
declare
  old jsonb := (select data from analysis_settings where id = 1);
  admin_id uuid := (
    select user_id from private.app_user where role = 'admin' order by created_at limit 1
  );
  personal jsonb;
begin
  if old is null then
    return;
  end if;
  personal := jsonb_strip_nulls(jsonb_build_object(
    'risk', old -> 'risk',
    'alerts', nullif(
      coalesce(old -> 'alerts', '{}') || jsonb_strip_nulls(jsonb_build_object(
        'minor_gaps', old #> '{gaps,alert_minor_gaps}',
        'daily_brief', old #> '{copilot,daily_brief_enabled}',
        'daily_brief_time', old #> '{copilot,daily_brief_time}'
      )),
      '{}'
    ),
    'display', nullif(
      jsonb_strip_nulls(jsonb_build_object('show_minor_gaps', old #> '{gaps,show_minor_gaps}')),
      '{}'
    )
  ));
  -- Alert values saved before they were validated: drop any the API would now refuse, because a
  -- stored invalid value would make every later read and change of these settings fail. Python's
  -- zone list leaves out the posix/ and right/ copies and the special files.
  if personal #>> '{alerts,timezone}' is not null and (
    personal #>> '{alerts,timezone}' like 'posix/%'
    or personal #>> '{alerts,timezone}' like 'right/%'
    or personal #>> '{alerts,timezone}' in ('localtime', 'posixrules', 'Factory')
    or not exists (select 1 from pg_timezone_names where name = personal #>> '{alerts,timezone}')
  ) then
    personal := personal #- '{alerts,timezone}';
  end if;
  if personal #>> '{alerts,daily_brief_time}' !~ '^([01][0-9]|2[0-3]):[0-5][0-9]$' then
    personal := personal #- '{alerts,daily_brief_time}';
  end if;
  -- CASE, because Postgres does not promise to evaluate AND from left to right.
  if personal #> '{alerts,quiet_hours}' is not null and not coalesce(
    case when jsonb_typeof(personal #> '{alerts,quiet_hours}') = 'array' then
      jsonb_array_length(personal #> '{alerts,quiet_hours}') = 2
        and personal #>> '{alerts,quiet_hours,0}' ~ '^([01][0-9]|2[0-3]):[0-5][0-9]$'
        and personal #>> '{alerts,quiet_hours,1}' ~ '^([01][0-9]|2[0-3]):[0-5][0-9]$'
    end,
    false
  ) then
    personal := personal #- '{alerts,quiet_hours}';
  end if;
  if personal -> 'alerts' = '{}' then
    personal := personal - 'alerts';
  end if;

  if personal <> '{}' then
    if admin_id is null then
      raise exception 'settings hold personal values, but there is no owner to move them to';
    end if;
    insert into user_settings (user_id, data) values (admin_id, personal);
  end if;
  update analysis_settings
    set data = ((data - 'risk') - 'alerts')
      #- '{gaps,show_minor_gaps}' #- '{gaps,alert_minor_gaps}'
      #- '{copilot,daily_brief_enabled}' #- '{copilot,daily_brief_time}'
    where id = 1;
end
$$;

-- The admin chooses which instruments are analysed (instrument.watched); each user picks which
-- of those they follow, get plans for and get alerts about.
create table user_watchlist (
  user_id uuid not null references private.app_user (user_id) on delete cascade,
  instrument_id bigint not null references instrument (id) on delete cascade,
  primary key (user_id, instrument_id)
);

-- Per-user trading data --------------------------------------------------------------------------

-- Plans are personal: their filters and sizing come from each user's settings.
alter table trade_plan
  add column user_id uuid not null references private.app_user (user_id) on delete cascade,
  add constraint trade_plan_id_user_key unique (id, user_id);
drop index trade_plan_status_idx;
create index trade_plan_user_idx on trade_plan (user_id, status, created_at desc);

-- A journal entry belongs to the same user as its plan; the composite key enforces it.
alter table journal
  add column user_id uuid not null,
  drop constraint journal_trade_plan_id_fkey,
  add constraint journal_trade_plan_fkey
    foreign key (trade_plan_id, user_id) references trade_plan (id, user_id) on delete cascade;
create index journal_user_idx on journal (user_id, created_at desc);

alter table alert
  add column user_id uuid not null references private.app_user (user_id) on delete cascade;
drop index alert_dedupe_idx;
create index alert_dedupe_idx on alert (user_id, dedupe_key, sent_at desc);

-- Events: user_id null means shared (scenario, gap, health); otherwise only that user sees it.
alter table event
  add column user_id uuid references private.app_user (user_id) on delete cascade,
  add constraint event_personal_types_have_a_user
    check (type not in ('plan', 'alert') or user_id is not null);
create index event_user_idx on event (user_id, ts desc);

-- Access -----------------------------------------------------------------------------------------

alter table user_settings enable row level security;
alter table user_watchlist enable row level security;
revoke all on user_settings, user_watchlist from anon, authenticated;

-- Browsers read only events, through Realtime: shared ones and their own, as a member with a
-- TOTP-verified session who has replaced their one-time password.
create policy "members read shared and own events" on event
  for select to authenticated
  using (
    (select private.is_member())
    and (select auth.jwt() ->> 'aal') = 'aal2'
    and (user_id is null or user_id = (select auth.uid()))
  );

-- The per-user tables are not granted to browser roles; the API reads them for the signed-in user.
-- These policies keep each user to their own rows should a table ever be granted.
create policy "own rows" on user_settings for select to authenticated
  using (user_id = (select auth.uid()) and (select auth.jwt() ->> 'aal') = 'aal2');
create policy "own rows" on user_watchlist for select to authenticated
  using (user_id = (select auth.uid()) and (select auth.jwt() ->> 'aal') = 'aal2');
create policy "own rows" on trade_plan for select to authenticated
  using (user_id = (select auth.uid()) and (select auth.jwt() ->> 'aal') = 'aal2');
create policy "own rows" on journal for select to authenticated
  using (user_id = (select auth.uid()) and (select auth.jwt() ->> 'aal') = 'aal2');
create policy "own rows" on alert for select to authenticated
  using (user_id = (select auth.uid()) and (select auth.jwt() ->> 'aal') = 'aal2');
