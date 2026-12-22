-- Trade planner (#25). Spec: Trade planner; Core tables (trade_plan, journal); Users and access >
-- Isolation. Access is unchanged: RLS on, nothing granted to browser roles, "own rows" policies.
-- Columns are added NOT NULL without defaults: no plan exists before M6, so the migration fails
-- loudly instead of guessing values if that ever changes.

alter table trade_plan
  -- The analysed series the plan came from (the scenario's instrument). instrument_id is the
  -- perpetual the plan is for (data.plan_instrument).
  add column analysis_instrument_id bigint not null references instrument (id),
  add column tf text not null check (tf in ('15m', '1h', '4h', '1d', '1w')),
  -- The bar close the plan was made at; scenario_as_of is the snapshot's, which may be older.
  add column as_of timestamptz not null,
  add column entry_kind text not null check (entry_kind in ('limit', 'stop')),
  -- The perpetual entry price; `entry` holds both prices, the zone and the rule.
  add column entry_price double precision not null check (entry_price > 0),
  -- What the plan card shows beyond the columns: spot equivalents, basis, invalidation, sizing
  -- details, the scenario summary.
  add column detail jsonb not null default '{}',
  add column armed_at timestamptz,
  add column status_changed_at timestamptz,
  add column status_reason text,
  add constraint trade_plan_stop_beyond_entry check (
    stop > 0 and case side when 'long' then stop < entry_price else stop > entry_price end),
  add constraint trade_plan_rr_positive check (rr_tp1 > 0),
  add constraint trade_plan_armed_has_time check (status <> 'armed' or armed_at is not null),
  add constraint trade_plan_expires_after_as_of check (expires_at is null or expires_at > as_of),
  -- One plan per user, scenario, setup and entry kind. The planner also skips a setup that already
  -- has a plan in any status but expired.
  add constraint trade_plan_setup_key unique (user_id, scenario_id, setup_type, entry_kind);

comment on column trade_plan.instrument_id is 'The perpetual the plan is for (data.plan_instrument)';
comment on column trade_plan.stop is 'Perpetual stop price: the invalidation plus the buffer';

-- The worker's per-user read: open plans of one analysed instrument and timeframe.
create index trade_plan_open_idx on trade_plan (user_id, analysis_instrument_id, tf)
  where status in ('proposed', 'armed');

alter table journal
  add constraint journal_fill_positive check (fill_price is null or fill_price > 0),
  add constraint journal_exit_positive check (exit_price is null or exit_price > 0),
  add constraint journal_prices_need_taken
    check (taken or (fill_price is null and exit_price is null)),
  add constraint journal_notes_length check (notes is null or char_length(notes) <= 2000);

create index journal_plan_idx on journal (trade_plan_id, created_at);
