-- Journal matching (M9·2, #36). A confirmed match links fills to a plan (execution.trade_plan_id,
-- there since #35) and writes one journal entry with the prices the member confirmed: disconnecting
-- the account deletes the fills, the journal stays. Additive: the code before it ignores all of it.
-- Access is unchanged: RLS stays on, and browsers hold nothing on either table.

alter table execution
  add column no_plan boolean not null default false,
  add constraint execution_no_plan_unlinked check (not no_plan or trade_plan_id is null);
comment on column execution.no_plan is
  'The member said that what this fill opened belongs to none of their plans: not proposed again.';
comment on column execution.trade_plan_id is
  'The plan whose trade this fill opened, or only closed. A fill that turns a position is linked by what it opened.';
comment on column exchange_account.fills_through is
  'Executions are complete up to here; one listed up to an hour late is picked up by the next rounds.';

-- The fills of a plan's instrument since its oldest plan.
create index execution_instrument_idx on execution (account_id, instrument_id, ts desc)
  where instrument_id is not null;

alter table journal
  add column from_fills boolean not null default false,
  add column before_status text,
  add column before_reason text,
  add column before_changed_at timestamptz,
  add constraint journal_from_fills_has_price
    check (not from_fills or (taken and fill_price is not null)),
  add constraint journal_before_status check (
    before_status is null or before_status in ('proposed', 'armed', 'taken', 'expired', 'closed')),
  add constraint journal_before_with_match check (from_fills = (before_status is not null)),
  add constraint journal_before_complete check (
    before_status is not null or (before_reason is null and before_changed_at is null));
create unique index journal_one_match_per_plan on journal (trade_plan_id) where from_fills;
comment on column journal.from_fills is
  'Written by confirming a match; changing the match replaces it. At most one per plan.';
comment on column journal.before_status is
  'The plan''s status before the match, with before_reason and before_changed_at: undoing restores them.';
