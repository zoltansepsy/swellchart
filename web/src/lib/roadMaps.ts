/**
 * Road maps (GET/POST /road-maps, PUT and DELETE /road-maps/{id}, PUT /road-maps/{id}/stage).
 * Mirrors backend/src/swellchart/api/road_maps.py; change both together. Times are ISO strings,
 * dates `YYYY-MM-DD`, `reversal` a fraction. A road map is not a trade signal.
 *
 * The notification tray reads this file, so it imports nothing from features/.
 */
import { api } from '@/lib/api'
import type { Direction } from '@/lib/contract'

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
