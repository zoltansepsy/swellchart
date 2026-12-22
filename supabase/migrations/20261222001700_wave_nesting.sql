-- Multi-timeframe nesting (#22). A snapshot's parent is a current scenario of the next higher
-- timeframe, one degree up (spec: Degrees and timeframes); children are derived from it at read
-- time. There is no foreign key to scenario_head (id): scenario_head already references scenario,
-- so the two tables would reference each other and break clean-ups and pruning.
comment on column scenario.parent_id is
  'Id of the scenario on the next higher timeframe this count lies inside (null: none fits)';

alter table scenario
  add constraint scenario_parent_not_self check (parent_id is null or parent_id <> id);
