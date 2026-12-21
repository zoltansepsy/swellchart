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
  created_at timestamptz not null default now()
);

alter table private.app_user enable row level security;
revoke all on private.app_user from anon, authenticated;

-- The single owner of the first schema becomes the first admin.
insert into private.app_user (user_id, role, must_change_password)
  select user_id, 'admin', false from private.app_owner;

drop policy "owner reads events" on event;
drop function private.is_owner();
drop table private.app_owner;

-- A member who has replaced their one-time password.
create function private.is_member() returns boolean
  language sql stable security definer set search_path = ''
as $$
  select exists (
    select 1 from private.app_user
    where user_id = (select auth.uid()) and not must_change_password
  );
$$;

revoke all on function private.is_member() from public;
grant execute on function private.is_member() to authenticated;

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
