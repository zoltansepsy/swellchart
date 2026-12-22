-- Telegram alerts with per-user chat linking (#26). Spec: UI, alerts and API › Alerts (Telegram);
-- Users and access › Engine, alerts and copilot, Isolation; Data layer › Data quality.
-- Access: RLS on every new table and nothing granted to browser roles. The per-user tables get the
-- same "own rows" select policy as the others, a second line of defence should one ever be
-- granted. The worker and the API connect directly and bypass RLS.

-- Chat links -------------------------------------------------------------------------------------

-- One chat per user and one user per chat (linking a chat moves it from whoever had it).
create table telegram_link (
  user_id uuid primary key references private.app_user (user_id) on delete cascade,
  chat_id bigint not null unique,
  username text check (username is null or char_length(username) <= 64),
  first_name text check (first_name is null or char_length(first_name) <= 128),
  linked_at timestamptz not null default now(),
  -- Set when Telegram refuses delivery (bot blocked, chat gone); cleared when the user unblocks
  -- the bot or links again. Nothing is sent to a blocked chat.
  blocked_at timestamptz
);

-- One-time link codes, stored only as SHA-256 digests. A new code replaces the user's older ones.
create table telegram_link_code (
  code_digest bytea primary key check (octet_length(code_digest) = 32),
  user_id uuid not null references private.app_user (user_id) on delete cascade,
  created_at timestamptz not null default now(),
  expires_at timestamptz not null,
  consumed_at timestamptz,
  consumed_chat_id bigint,
  constraint telegram_link_code_expires_after_created check (expires_at > created_at),
  constraint telegram_link_code_consumed_has_chat
    check ((consumed_at is null) = (consumed_chat_id is null))
);
create index telegram_link_code_user_idx on telegram_link_code (user_id);

-- The bot: its username (written by the worker at start, read by the API for deep links) and the
-- getUpdates offset (the next update_id to ask for). updated_at is when the offset last moved: an
-- old offset is not trusted, as Telegram restarts its ids at random after a quiet week.
create table telegram_bot_state (
  id smallint primary key default 1 check (id = 1),
  bot_username text,
  update_offset bigint not null default 0 check (update_offset >= 0),
  updated_at timestamptz not null default now()
);
insert into telegram_bot_state (id) values (1);

-- Replaces the user's codes with a new one.
create function private.create_telegram_link_code(
  p_user_id uuid, p_code_digest bytea, p_expires_at timestamptz
) returns void
  language sql set search_path = ''
as $$
  delete from public.telegram_link_code where user_id = p_user_id;
  insert into public.telegram_link_code (code_digest, user_id, expires_at)
    values (p_code_digest, p_user_id, p_expires_at);
$$;

-- Consumes a code once, before it expires, and links the chat to the code's user, moving the chat
-- from any other user. Returns the user, or null when the code is unknown, used or expired.
create function private.consume_telegram_link_code(
  p_code_digest bytea, p_chat_id bigint, p_username text, p_first_name text, p_now timestamptz
) returns uuid
  language plpgsql set search_path = ''
as $$
declare
  v_user uuid;
begin
  update public.telegram_link_code
    set consumed_at = p_now, consumed_chat_id = p_chat_id
    where code_digest = p_code_digest and consumed_at is null and expires_at > p_now
    returning user_id into v_user;
  if v_user is null then
    return null;
  end if;
  delete from public.telegram_link where chat_id = p_chat_id and user_id <> v_user;
  insert into public.telegram_link (user_id, chat_id, username, first_name, linked_at)
    values (v_user, p_chat_id, p_username, p_first_name, p_now)
    on conflict (user_id) do update set chat_id = excluded.chat_id,
      username = excluded.username, first_name = excluded.first_name,
      linked_at = excluded.linked_at, blocked_at = null;
  return v_user;
end
$$;

revoke all on function private.create_telegram_link_code(uuid, bytea, timestamptz) from public;
revoke all on function private.consume_telegram_link_code(bytea, bigint, text, text, timestamptz)
  from public;

-- Alerts -----------------------------------------------------------------------------------------

-- The M0 table was never written: rows are now an outbox. pending (due at deliver_after, which is
-- the end of quiet hours for a held alert) → sending (claimed) → sent; or suppressed (a duplicate
-- within the user's window), failed, expired (not sent in time, or no longer true).
alter table alert
  alter column sent_at drop not null,
  alter column sent_at drop default,
  add column created_at timestamptz not null default now(),
  add column status text not null default 'pending',
  add column reason text,
  add column event_id bigint references event (id) on delete set null,
  add column summary text not null default '',
  add column message text not null default '',
  add column link text,
  -- Feeds the alert depends on; it waits while any of them is stale (spec: Data quality).
  add column feed_instrument_ids bigint[] not null default '{}',
  add column deliver_after timestamptz not null default now(),
  -- When a wait the member's own settings ask for ends (quiet hours, the repeat window of a feed
  -- alert). An alert expires 24 hours after it was made, or an hour after this if that is later.
  add column held_until timestamptz,
  add column attempts integer not null default 0 check (attempts >= 0),
  add column claimed_at timestamptz,
  add column chat_id bigint,
  add column telegram_message_id bigint,
  add column last_error text check (last_error is null or char_length(last_error) <= 500);

-- Rows written before this migration (none are expected) were sent.
update alert set status = 'sent' where sent_at is not null;

-- Mirrored in swellchart/domain.py (AlertType, AlertStatus, AlertReason).
alter table alert
  add constraint alert_type_known check (type in (
    'new_plan', 'plan_entry_zone', 'scenario_invalidated', 'target_reached', 'gap_filled',
    'new_gap', 'gap_proximity', 'feed_stale', 'feed_recovered', 'test'
  )),
  add constraint alert_status_known
    check (status in ('pending', 'sending', 'sent', 'suppressed', 'failed', 'expired')),
  add constraint alert_reason_known check (reason is null or reason in (
    'quiet_hours', 'retry', 'duplicate', 'chat_blocked', 'not_linked', 'rejected',
    'too_many_attempts', 'feed_stale', 'outdated', 'too_old'
  )),
  add constraint alert_channel_known check (channel in ('telegram')),
  add constraint alert_sent_has_time check ((status = 'sent') = (sent_at is not null));

drop index alert_dedupe_idx;
create index alert_dedupe_idx on alert (user_id, dedupe_key, created_at desc);
create index alert_user_recent_idx on alert (user_id, created_at desc, id desc);
create index alert_due_idx on alert (deliver_after, id) where status in ('pending', 'sending');
-- One alert per user, event and key, however often a batch is retried.
create unique index alert_event_once_idx on alert (event_id, user_id, dedupe_key)
  where event_id is not null;

-- Reading the event table exactly once ------------------------------------------------------------

-- Event ids are taken at insert, not at commit, so "the last id seen" can step over a row that a
-- slower transaction commits later. The engine instead marks each event it handled
-- (alert_event_done) and reads every event above floor_id that is not marked. floor_id moves up to
-- the newest event marked more than 30 minutes ago, and marks at or below it are deleted.
create table alert_cursor (
  id smallint primary key default 1 check (id = 1),
  floor_id bigint not null check (floor_id >= 0),
  updated_at timestamptz not null default now()
);
-- Events written before this migration are not alerted.
insert into alert_cursor (floor_id) select coalesce(max(id), 0) from event;

create table alert_event_done (
  event_id bigint primary key references event (id) on delete cascade,
  done_at timestamptz not null
);
create index alert_event_done_at_idx on alert_event_done (done_at);

-- Gap proximity: a row means the user's alert for this gap fired and has not re-armed yet.
create table alert_gap_proximity (
  user_id uuid not null references private.app_user (user_id) on delete cascade,
  gap_id bigint not null references gap (id) on delete cascade,
  fired_at timestamptz not null,
  distance double precision not null check (distance >= 0),
  primary key (user_id, gap_id)
);
create index alert_gap_proximity_gap_idx on alert_gap_proximity (gap_id);

-- When price first entered a gap, so that a `partial` gap event carries its own time. Null for a
-- gap entered before this column existed: its age is unknown and it is not alerted.
alter table gap_fill add column entered_at timestamptz;

-- Access -----------------------------------------------------------------------------------------

alter table telegram_link enable row level security;
alter table telegram_link_code enable row level security;
alter table telegram_bot_state enable row level security;
alter table alert_cursor enable row level security;
alter table alert_event_done enable row level security;
alter table alert_gap_proximity enable row level security;
revoke all on telegram_link, telegram_link_code, telegram_bot_state, alert_cursor,
  alert_event_done, alert_gap_proximity from anon, authenticated;

create policy "own rows" on telegram_link for select to authenticated
  using (user_id = (select auth.uid()) and (select auth.jwt() ->> 'aal') = 'aal2');
create policy "own rows" on telegram_link_code for select to authenticated
  using (user_id = (select auth.uid()) and (select auth.jwt() ->> 'aal') = 'aal2');
create policy "own rows" on alert_gap_proximity for select to authenticated
  using (user_id = (select auth.uid()) and (select auth.jwt() ->> 'aal') = 'aal2');
