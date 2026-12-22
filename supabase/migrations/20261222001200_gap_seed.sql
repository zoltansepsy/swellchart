-- Seed gap levels (#17; spec: Gap module › Seed list for reconciliation).

-- One seed row per instrument and list date, so loading the list (`swellchart-data gaps seed`) is
-- idempotent.
create unique index gap_seed_idx on gap (instrument_id, formed_at) where source = 'seed';

-- A seed level is never an FVG and never belongs to a stored break: the fill tracker and the
-- session-gap reconcile only handle computed rows.
alter table gap add constraint gap_seed_shape
  check (source = 'computed' or (kind <> 'fvg' and session_break_id is null));
