-- Triangle thrust (#66). A plan whose entry moves keeps the level of one bar once it stops being
-- proposed (armed, taken, expired or dismissed, whichever is first). No other column says which:
-- status_changed_at is overwritten by every later change. Nullable without a default, so it is
-- safe on a table with rows; null for a proposed plan and for every plan with a fixed entry.
-- Access is unchanged.

alter table trade_plan
  add column entry_bar timestamptz,
  add constraint trade_plan_entry_bar_after_proposed check (
    entry_bar is null or (status <> 'proposed' and entry_bar >= as_of));

comment on column trade_plan.entry_bar is
  'Moving entry only: ts_open of the bar whose level the plan keeps. Set once, never moved.';
