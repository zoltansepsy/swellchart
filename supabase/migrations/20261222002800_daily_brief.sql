-- Daily brief by Telegram (M8·2, #33). Spec: AI copilot › Optional daily brief; Users and access.
-- The worker writes both tables; the API and browsers do not read them. Briefs themselves are rows
-- in `alert`, like every other Telegram message.

-- Mirrored in swellchart/domain.py (AlertType).
alter table alert drop constraint alert_type_known;
alter table alert add constraint alert_type_known check (type in (
  'new_plan', 'plan_entry_zone', 'scenario_invalidated', 'target_reached', 'gap_filled',
  'new_gap', 'gap_proximity', 'feed_stale', 'feed_recovered', 'test', 'daily_brief'
));

-- Personal: when the user's last queued brief was due. It is compared and set in the transaction
-- that queues the next one, so a user never gets two briefs for one local day.
create table daily_brief (
  user_id uuid primary key references private.app_user (user_id) on delete cascade,
  last_due_at timestamptz not null,
  updated_at timestamptz not null default now()
);

-- Shared: one instrument's facts as of one 15-minute bar close, and the opening the model wrote
-- from them. Never holds anything about a user. The worker deletes rows older than 30 days.
create table brief_section (
  instrument_id bigint not null references instrument (id) on delete cascade,
  bar_close timestamptz not null,
  facts jsonb not null check (jsonb_typeof(facts) = 'object'),
  lead_text text check (lead_text is null or char_length(lead_text) between 1 and 400),
  lead_status text not null,
  model text,  -- the model that answered; null when none was called
  input_tokens integer not null default 0 check (input_tokens >= 0),
  output_tokens integer not null default 0 check (output_tokens >= 0),
  created_at timestamptz not null default now(),
  primary key (instrument_id, bar_close),
  -- Mirrored in swellchart/domain.py (BriefLeadStatus).
  constraint brief_section_lead_status_known
    check (lead_status in ('written', 'rejected', 'failed', 'skipped')),
  constraint brief_section_lead_has_text check ((lead_status = 'written') = (lead_text is not null))
);
create index brief_section_bar_close_idx on brief_section (bar_close);

alter table daily_brief enable row level security;
alter table brief_section enable row level security;
revoke all on daily_brief, brief_section from anon, authenticated;

-- Not granted to browser roles; a second line of defence should the table ever be granted.
create policy "own rows" on daily_brief for select to authenticated
  using (user_id = (select auth.uid()) and (select auth.jwt() ->> 'aal') = 'aal2');
