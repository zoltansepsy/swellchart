-- Road map alerts (#105): three alert types, and one alert for each transition of a road map.

-- Mirrored in swellchart/domain.py (AlertType).
alter table alert drop constraint alert_type_known;
alter table alert add constraint alert_type_known check (type in (
  'new_plan', 'plan_entry_zone', 'scenario_invalidated', 'target_reached', 'gap_filled',
  'new_gap', 'gap_proximity', 'feed_stale', 'feed_recovered', 'test', 'daily_brief',
  'account_key', 'account_key_expiry', 'account_sync_failing', 'account_margin_mode',
  'position_no_stop', 'position_near_liquidation',
  'road_map_zone', 'road_map_stage_done', 'road_map_cancelled'
));

-- A road map alert's key names its transition (map, stage, kind, visit), so a member is told of
-- each one once, however often it is read. Mirrored in swellchart/domain.py (ROAD_MAP_ALERTS).
create unique index alert_road_map_once_idx on alert (user_id, dedupe_key)
  where type in ('road_map_zone', 'road_map_stage_done', 'road_map_cancelled');
