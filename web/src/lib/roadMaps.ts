/**
 * Road maps (GET/POST /road-maps, PUT and DELETE /road-maps/{id}, PUT /road-maps/{id}/stage).
 * Mirrors backend/src/swellchart/api/road_maps.py; change both together. Times are ISO strings,
 * dates `YYYY-MM-DD`, `reversal` a fraction. A road map is not a trade signal.
 *
 * GET /road-maps/{id}/agreement and GET /zone-measure mirror api/road_map_engine.py.
 *
 * The notification tray reads this file, so it imports nothing from features/.
 */
import { api } from '@/lib/api'
import type { CalibratedLikelihood, Direction, Pattern, Timeframe } from '@/lib/contract'

export type RoadMapStatus = 'active' | 'done' | 'cancelled'

export interface RoadMapStage {
  number: number
  direction: Direction
  /** Null going down: no lower end. */
  low: number | null
  /** Null going up: no upper end. */
  high: number | null
  window_from: string | null
  window_to: string | null
  note: string | null
  /** As typed; the levels in force are on `active`. */
  cancel_below: number | null
  cancel_above: number | null
  entered_at: string | null
  extreme: number | null
  extreme_at: string | null
  done_at: string | null
  done_by: 'price' | 'manual' | null
}

export interface CancelLevel {
  price: number
  /** Typed by the member, not taken from the previous stage. */
  own: boolean
}

export interface ActiveStage {
  number: number
  entered: boolean
  entry_price: number
  /** Only once reached. */
  done_level: number | null
  cancel_below: CancelLevel | null
  cancel_above: CancelLevel | null
}

export interface RoadMap {
  id: number
  name: string
  instrument: string
  reversal: number
  revision: number
  status: RoadMapStatus
  status_at: string
  stages: RoadMapStage[]
  active: ActiveStage | null
  cancelled: { price: number; side: 'below' | 'above'; own: boolean } | null
  price: { price: number; at: string } | null
  evaluated_through: string
  created_at: string
  updated_at: string
}

export interface RoadMapList {
  road_maps: RoadMap[]
  defaults: { reversal: number; max_stages: number; max_road_maps: number }
}

export interface StageIn {
  direction: Direction
  low: number | null
  high: number | null
  window_from: string | null
  window_to: string | null
  note: string | null
  cancel_below: number | null
  cancel_above: number | null
  /** The stage's number before this edit, so that its progress follows it. */
  was?: number | null
}

export interface RoadMapIn {
  name: string
  instrument: string
  reversal: number
  stages: StageIn[]
}

export interface RoadMapEdit {
  name: string
  reversal: number
  stages: StageIn[]
  revision: number
}

export const fetchRoadMaps = (signal?: AbortSignal) => api<RoadMapList>('/road-maps', { signal })

/** `key` is made once per new road map: the same one again returns the stored map. */
export const createRoadMap = (body: RoadMapIn, key: string) =>
  api<RoadMap>(`/road-maps?key=${encodeURIComponent(key)}`, {
    method: 'POST',
    body: JSON.stringify(body),
  })

export const updateRoadMap = (id: number, body: RoadMapEdit) =>
  api<RoadMap>(`/road-maps/${id}`, { method: 'PUT', body: JSON.stringify(body) })

/** `stage` is the number to make active; one past the last marks all done. */
export const setRoadMapStage = (id: number, stage: number) =>
  api<RoadMap>(`/road-maps/${id}/stage`, { method: 'PUT', body: JSON.stringify({ stage }) })

export const deleteRoadMap = (id: number) => api<void>(`/road-maps/${id}`, { method: 'DELETE' })

export type Verdict = 'agrees' | 'short' | 'beyond' | 'no_target' | 'disagrees'

export interface EngineCount {
  scenario_id: string
  rank: number
  pattern: Pattern
  direction: Direction
  /** In the degree's notation. */
  position: string
  next_move: Direction
  /** Ranks counts on one timeframe; not a probability. */
  relative_confidence: number
  calibrated: CalibratedLikelihood | null
  verdict: Verdict
  /** The nearest target still ahead. */
  target: { low: number; high: number; basis: string[]; log_scale: boolean } | null
}

export interface TimeframeView {
  timeframe: Timeframe
  /** Null: never analysed. */
  as_of: string | null
  stale: boolean
  /** How many counts were compared. */
  counts: number
  agreeing: EngineCount[]
  /** A sum of relative likelihoods: not the probability of the road map. */
  agreeing_likelihood: number
  same_direction_likelihood: number
  /** The leading count, when it does not agree. */
  leading: EngineCount | null
}

export interface Agreement {
  road_map_id: number
  status: RoadMapStatus
  /** Null: done or cancelled, so nothing is compared. */
  stage: { number: number; direction: Direction; low: number | null; high: number | null } | null
  instrument: string
  /** Whose counts were read; null: the instrument is not analysed. */
  counts_instrument: string | null
  price: { price: number; at: string } | null
  timeframes: TimeframeView[]
}

export interface LevelFound {
  low: number
  /** Equal to `low` for a single price. */
  high: number
  source: 'target' | 'gap' | 'retracement'
  text: string
}

export interface ZoneMeasure {
  instrument: string
  series: string
  low: number | null
  high: number | null
  inside: LevelFound[]
  left_out: number
  /** `distance_pct`: beyond the zone's edge, a fraction of the edge. */
  below: (LevelFound & { distance_pct: number }) | null
  above: (LevelFound & { distance_pct: number }) | null
  notes: string[]
  /** Counts read that are behind. */
  stale: { timeframe: Timeframe; as_of: string }[]
}

export interface Zone {
  instrument: string
  low: number | null
  high: number | null
}

export const fetchAgreement = (id: number, signal?: AbortSignal) =>
  api<Agreement>(`/road-maps/${id}/agreement`, { signal })

export function fetchZoneMeasure({ instrument, low, high }: Zone, signal?: AbortSignal) {
  const query = new URLSearchParams({ instrument })
  if (low !== null) query.set('low', String(low))
  if (high !== null) query.set('high', String(high))
  return api<ZoneMeasure>(`/zone-measure?${query}`, { signal })
}
