-- Copilot (M8·1, #31): conversations, their messages and each user's daily message count.
-- Personal data. Like the other per-user tables, they are not granted to browser roles: the API
-- reads and writes them for the signed-in user only.

create table copilot_conversation (
  id bigint generated always as identity primary key,
  user_id uuid not null references private.app_user (user_id) on delete cascade,
  title text not null check (char_length(title) between 1 and 120),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique (id, user_id)
);
create index copilot_conversation_user_recent
  on copilot_conversation (user_id, updated_at desc, id desc);

create table copilot_message (
  id bigint generated always as identity primary key,
  conversation_id bigint not null,
  user_id uuid not null,
  role text not null check (role in ('user', 'assistant')),
  content text not null check (char_length(content) between 1 and 20000),
  -- The outcome of an assistant turn; null on the user's message.
  status text check (status in ('answered', 'refused', 'incomplete')),
  number_check jsonb,                 -- {status, removed, note}; assistant only
  topic jsonb,                        -- {kind, id} the user opened the copilot from; user only
  tool_calls jsonb not null default '[]'::jsonb check (jsonb_typeof(tool_calls) = 'array'),
  model text,                         -- the model that answered
  usage jsonb,                        -- tokens of the turn; assistant only
  created_at timestamptz not null default now(),
  foreign key (conversation_id, user_id)
    references copilot_conversation (id, user_id) on delete cascade,
  check ((role = 'user') = (status is null))
);
create index copilot_message_conversation on copilot_message (conversation_id, id);

-- Messages counted against the daily cap (copilot.max_messages_per_user_per_day), per user and
-- UTC day, with the tokens spent. Deleting a conversation leaves the count.
create table copilot_usage (
  user_id uuid not null references private.app_user (user_id) on delete cascade,
  day date not null,
  messages integer not null default 0 check (messages >= 0),
  input_tokens bigint not null default 0 check (input_tokens >= 0),
  output_tokens bigint not null default 0 check (output_tokens >= 0),
  cache_read_tokens bigint not null default 0 check (cache_read_tokens >= 0),
  cache_write_tokens bigint not null default 0 check (cache_write_tokens >= 0),
  primary key (user_id, day)
);

alter table copilot_conversation enable row level security;
alter table copilot_message enable row level security;
alter table copilot_usage enable row level security;
revoke all on copilot_conversation, copilot_message, copilot_usage from anon, authenticated;

-- Not granted to browser roles; these policies keep each user to their own rows should a table
-- ever be granted.
create policy "own rows" on copilot_conversation for select to authenticated
  using (user_id = (select auth.uid()) and (select auth.jwt() ->> 'aal') = 'aal2');
create policy "own rows" on copilot_message for select to authenticated
  using (user_id = (select auth.uid()) and (select auth.jwt() ->> 'aal') = 'aal2');
create policy "own rows" on copilot_usage for select to authenticated
  using (user_id = (select auth.uid()) and (select auth.jwt() ->> 'aal') = 'aal2');
