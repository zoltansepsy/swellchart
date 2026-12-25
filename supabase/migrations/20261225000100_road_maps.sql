-- Road maps (#105): a member's own big-picture scenario, in stages. Personal: RLS on, nothing granted to browser roles; the API
-- and the worker connect directly. `event` says when to ask the API again.

-- Mirrored in swellchart/domain.py (EventType).
alter table event drop constraint event_type_check;
alter table event add constraint event_type_check
  check (type in ('scenario', 'gap', 'plan', 'alert', 'health', 'backtest', 'account', 'road_map'));
alter table event drop constraint event_personal_types_have_a_user;
alter table event add constraint event_personal_types_have_a_user
  check (type not in ('plan', 'alert', 'backtest', 'account', 'road_map') or user_id is not null);

create table road_map (
  id bigint generated always as identity primary key,
  user_id uuid not null references private.app_user (user_id) on delete cascade,
  instrument_id bigint not null references instrument (id),
  name text not null check (char_length(name) between 1 and 80),
  -- How far price must turn back from a reached stage's extreme for the stage to be done; a fraction.
  reversal double precision not null check (reversal >= 0.01 and reversal <= 0.5),
  status text not null default 'active',
  status_at timestamptz not null default now(),
  active_stage smallint not null default 1 check (active_stage between 1 and 12),
  -- Grows each time a stage becomes the active one: tells a second visit to a stage from the first.
  visit integer not null default 1 check (visit > 0),
  -- 1m bars that closed up to here have been looked at; the worker never reads them again.
  evaluated_through timestamptz not null,
  cancel_level double precision check (cancel_level > 0 and cancel_level < 'Infinity'),
  cancel_side text check (cancel_side in ('below', 'above')),
  cancel_own boolean,  -- the level was typed by the member, not taken from the previous stage
  revision integer not null default 1 check (revision > 0),  -- grows with the member's own edits only
  created_key uuid,  -- the client's key: a create sent twice is stored once
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint road_map_id_user_key unique (id, user_id),
  constraint road_map_created_key unique (user_id, created_key),
  -- Mirrored in swellchart/domain.py (RoadMapStatus).
  constraint road_map_status_known check (status in ('active', 'done', 'cancelled')),
  constraint road_map_cancelled_says_why
    check ((status = 'cancelled') = (cancel_level is not null) and (cancel_level is null) = (cancel_side is null)
      and (cancel_level is null) = (cancel_own is null))
);
create index road_map_user_idx on road_map (user_id, id desc);
create index road_map_active_idx on road_map (instrument_id) where status = 'active';

-- user_id repeats the road map's, so that every read can be limited to the member.
create table road_map_stage (
  road_map_id bigint not null,
  user_id uuid not null,
  position smallint not null check (position between 1 and 12),
  direction text not null check (direction in ('up', 'down')),
  zone_low double precision check (zone_low > 0 and zone_low < 'Infinity'),    -- null: no lower end (down only)
  zone_high double precision check (zone_high > 0 and zone_high < 'Infinity'),  -- null: no upper end (up only)
  window_from date,
  window_to date,  -- inclusive
  note text check (char_length(note) between 1 and 500),
  cancel_below double precision check (cancel_below > 0 and cancel_below < 'Infinity'),
  cancel_above double precision check (cancel_above > 0 and cancel_above < 'Infinity'),
  entered_at timestamptz,
  extreme double precision check (extreme > 0 and extreme < 'Infinity'),  -- the lowest (down) or highest (up) price since
  extreme_at timestamptz,
  done_at timestamptz,
  done_by text check (done_by in ('price', 'manual')),  -- mirrored in swellchart/domain.py (RoadMapDoneBy)
  primary key (road_map_id, position),
  foreign key (road_map_id, user_id) references road_map (id, user_id) on delete cascade,
  constraint road_map_stage_has_near_edge
    check (case direction when 'up' then zone_low is not null else zone_high is not null end),
  constraint road_map_stage_zone_order check (zone_low is null or zone_high is null or zone_low < zone_high),
  constraint road_map_stage_window_order check (window_from is null or window_to is null or window_from <= window_to),
  constraint road_map_stage_cancel_outside check (
    (cancel_below is null or (zone_low is not null and cancel_below < zone_low))
    and (cancel_above is null or (zone_high is not null and cancel_above > zone_high))),
  constraint road_map_stage_entered_together
    check ((entered_at is null) = (extreme is null) and (extreme is null) = (extreme_at is null)),
  constraint road_map_stage_done_together check ((done_at is null) = (done_by is null))
);

alter table road_map enable row level security;
alter table road_map_stage enable row level security;
revoke all on road_map, road_map_stage from anon, authenticated;
-- Not granted to browser roles; a second line of defence should these ever be granted.
create policy "own rows" on road_map for select to authenticated
  using (user_id = (select auth.uid()) and (select auth.jwt() ->> 'aal') = 'aal2');
create policy "own rows" on road_map_stage for select to authenticated
  using (user_id = (select auth.uid()) and (select auth.jwt() ->> 'aal') = 'aal2');
