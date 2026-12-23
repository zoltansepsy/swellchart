-- Bybit account sync (M9·1, #35). Spec: Bybit account sync › Storage and API.
-- The API writes a sealed key it cannot open; the worker opens it, checks it and writes the rest.
-- Browsers read none of these tables: the API serves them, and `event` says when to ask again.
-- Quantities, prices and money are numeric here, not double precision as elsewhere: fills must add
-- up to exactly zero, and they are Bybit's own decimal strings.

-- Mirrored in swellchart/domain.py (EventType).
alter table event drop constraint event_type_check;
alter table event add constraint event_type_check
  check (type in ('scenario', 'gap', 'plan', 'alert', 'health', 'backtest', 'account'));
alter table event drop constraint event_personal_types_have_a_user;
alter table event add constraint event_personal_types_have_a_user
  check (type not in ('plan', 'alert', 'backtest', 'account') or user_id is not null);

-- Mirrored in swellchart/domain.py (AlertType).
alter table alert drop constraint alert_type_known;
alter table alert add constraint alert_type_known check (type in (
  'new_plan', 'plan_entry_zone', 'scenario_invalidated', 'target_reached', 'gap_filled',
  'new_gap', 'gap_proximity', 'feed_stale', 'feed_recovered', 'test', 'daily_brief',
  'account_key', 'account_key_expiry', 'account_sync_failing', 'account_margin_mode',
  'position_no_stop', 'position_near_liquidation'
));

-- Personal: one connected account per member.
create table exchange_account (
  id bigint generated always as identity primary key,
  user_id uuid not null unique references private.app_user (user_id) on delete cascade,
  venue text not null default 'bybit',
  label text check (label is null or char_length(label) between 1 and 60),
  -- A libsodium sealed box only the worker can open. Null once the key was refused.
  sealed_key bytea check (sealed_key is null or octet_length(sealed_key) between 49 and 4096),
  seal_key_id text,  -- which sealing key it was made for, to notice a rotation
  key_version integer not null default 1 check (key_version > 0),  -- a worker holding an older one writes nothing
  key_saved_at timestamptz not null default now(),
  status text not null default 'checking',
  reason text,
  -- What the last check found; null: not checked yet.
  checked_at timestamptz,
  read_only boolean,
  personal_key boolean,
  can_withdraw boolean,
  ip_bound boolean,
  account_type smallint,  -- Bybit's unifiedMarginStatus
  margin_mode text,
  key_expires_at timestamptz,
  expiry_warned_days smallint check (expiry_warned_days in (14, 2)),
  -- A digest of Bybit's user id: a key of another account must not inherit this one's rows.
  uid_digest text,
  maker_fee_rate numeric check (maker_fee_rate > -1 and maker_fee_rate < 1),
  taker_fee_rate numeric check (taker_fee_rate > -1 and taker_fee_rate < 1),
  fees_at timestamptz,
  last_sync_at timestamptz,   -- the last complete read
  state_read_at timestamptz,  -- when the stored positions were read; an older read never replaces them
  fills_through timestamptz,  -- executions are complete up to here
  failing_since timestamptz,
  overdue_alerted_at timestamptz,
  created_at timestamptz not null default now(),
  constraint exchange_account_id_user_key unique (id, user_id),
  constraint exchange_account_venue_known check (venue in ('bybit')),
  -- Mirrored in swellchart/domain.py (AccountStatus, AccountReason, MarginMode).
  constraint exchange_account_status_known
    check (status in ('checking', 'ok', 'failing', 'blocked', 'stopped')),
  constraint exchange_account_reason_known check (reason is null or reason in (
    'not_read_only', 'third_party_key', 'can_withdraw', 'ip_not_bound', 'sealing_key_changed',
    'key_rejected', 'key_expired',
    'ip_mismatch', 'missing_permission', 'not_unified', 'restricted',
    'rate_limited', 'unavailable', 'clock', 'unexpected_answer'
  )),
  constraint exchange_account_margin_mode_known
    check (margin_mode is null or margin_mode in ('isolated', 'cross', 'portfolio')),
  constraint exchange_account_stopped_has_no_key check ((status = 'stopped') = (sealed_key is null)),
  constraint exchange_account_seal_key_named check ((sealed_key is null) = (seal_key_id is null)),
  constraint exchange_account_problem_has_reason
    check ((status in ('checking', 'ok')) = (reason is null))
);

-- One row an hour, rewritten by every read within it.
create table account_snapshot (
  account_id bigint not null references exchange_account (id) on delete cascade,
  ts timestamptz not null,       -- the hour
  read_at timestamptz not null,  -- the read these figures are from
  equity_usd numeric not null check (equity_usd > '-Infinity' and equity_usd < 'Infinity'),
  coins jsonb not null check (jsonb_typeof(coins) = 'object'),
  primary key (account_id, ts)
);

-- The positions open now. A closed one is deleted; its history is in `execution`.
create table position (
  account_id bigint not null references exchange_account (id) on delete cascade,
  symbol text not null check (char_length(symbol) between 1 and 60),
  position_idx smallint not null check (position_idx between 0 and 2),  -- 0 one-way, 1 and 2 hedge mode
  -- Null for a symbol Swellchart has no instrument for. Never create one from here: `instrument`
  -- is shared, so it would tell every member what this one trades.
  instrument_id bigint references instrument (id) on delete set null,
  ts timestamptz not null,  -- when it was read
  opened_at timestamptz,
  side text not null,
  qty numeric not null check (qty > 0 and qty < 'Infinity'),
  entry_price numeric not null check (entry_price > 0 and entry_price < 'Infinity'),
  mark_price numeric check (mark_price > 0 and mark_price < 'Infinity'),
  liq_price numeric check (liq_price > 0 and liq_price < 'Infinity'),  -- null: Bybit gives none
  leverage numeric check (leverage > 0 and leverage < 'Infinity'),
  margin numeric check (margin >= 0 and margin < 'Infinity'),  -- positionIM, in settle_coin
  settle_coin text not null,
  auto_add_margin boolean not null,
  unrealised_pnl numeric check (unrealised_pnl > '-Infinity' and unrealised_pnl < 'Infinity'),
  -- Where the stops have closed it all, or the furthest one when they cover only stop_qty.
  stop numeric check (stop > 0 and stop < 'Infinity'),
  stop_qty numeric check (stop_qty > 0 and stop_qty <= qty),
  take_profit numeric check (take_profit > 0 and take_profit < 'Infinity'),  -- the nearest
  trailing_stop numeric check (trailing_stop > 0 and trailing_stop < 'Infinity'),  -- a distance
  exits jsonb not null default '[]' check (jsonb_typeof(exits) = 'array'),
  no_stop_since timestamptz,
  no_stop_alerted_at timestamptz,
  near_liq_at timestamptz,
  primary key (account_id, symbol, position_idx),
  constraint position_side_known check (side in ('long', 'short')),
  constraint position_stop_has_qty check ((stop is null) = (stop_qty is null))
);

-- Fills. user_id repeats the account's, so that a fill can only point at the same member's plan.
create table execution (
  account_id bigint not null,
  user_id uuid not null,
  exec_id text not null check (char_length(exec_id) between 1 and 100),
  order_id text not null check (char_length(order_id) <= 100),
  symbol text not null check (char_length(symbol) between 1 and 60),
  instrument_id bigint references instrument (id) on delete set null,
  trade_plan_id bigint,
  ts timestamptz not null,
  side text not null,
  kind text not null,
  qty numeric not null check (qty > 0 and qty < 'Infinity'),
  price numeric not null check (price > 0 and price < 'Infinity'),
  closed_qty numeric not null default 0 check (closed_qty >= 0 and closed_qty <= qty),
  fee numeric not null check (fee > '-Infinity' and fee < 'Infinity'),  -- negative: a rebate
  fee_coin text not null,
  maker boolean not null,
  primary key (account_id, exec_id),
  foreign key (account_id, user_id) references exchange_account (id, user_id) on delete cascade,
  foreign key (trade_plan_id, user_id) references trade_plan (id, user_id)
    on delete set null (trade_plan_id),
  -- Mirrored in swellchart/domain.py (FillSide, FillKind).
  constraint execution_side_known check (side in ('buy', 'sell')),
  constraint execution_kind_known
    check (kind in ('trade', 'adl', 'liquidation', 'settlement', 'block', 'other'))
);
create index execution_account_ts_idx on execution (account_id, ts desc, exec_id desc);
create index execution_plan_idx on execution (trade_plan_id) where trade_plan_id is not null;

-- Access: none for browsers.
alter table exchange_account enable row level security;
alter table account_snapshot enable row level security;
alter table position enable row level security;
alter table execution enable row level security;
revoke all on exchange_account, account_snapshot, position, execution from anon, authenticated;

-- Not granted to browser roles; a second line of defence should these ever be granted. The two
-- tables without a user_id have no policy, so a grant alone would still show nothing.
create policy "own rows" on exchange_account for select to authenticated
  using (user_id = (select auth.uid()) and (select auth.jwt() ->> 'aal') = 'aal2');
create policy "own rows" on execution for select to authenticated
  using (user_id = (select auth.uid()) and (select auth.jwt() ->> 'aal') = 'aal2');
