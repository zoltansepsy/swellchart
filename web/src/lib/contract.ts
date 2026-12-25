/**
 * The scenario output contract (spec: Elliott Wave engine → Output contract).
 * Mirrors backend/src/swellchart/contract.py; change both together.
 */

export type Timeframe = '15m' | '1h' | '4h' | '1d' | '1w'

export type Degree = 'Cycle' | 'Primary' | 'Intermediate' | 'Minor' | 'Minute' | 'Minuette'

export type Pattern =
  | 'impulse'
  | 'zigzag'
  | 'flat'
  | 'leading_diagonal'
  | 'ending_diagonal'
  | 'contracting_triangle'
  | 'combination'

export type Direction = 'up' | 'down'

export type ScenarioStatus =
  'candidate' | 'active' | 'target_hit' | 'invalidated' | 'completed' | 'superseded'

export interface WavePoint {
  ts?: string | null
  price?: number | null
  provisional?: boolean
}

export interface Wave {
  label: string
  start: WavePoint
  end: WavePoint
  confirmed?: boolean
  /** `label` in the degree's notation, e.g. "(3)". Absent on older payloads. */
  notation?: string | null
}

/** An open gap whose fill target lies just beyond the invalidation price (backend: InvalidationGap). */
export interface InvalidationGap {
  gap_id: number
  kind: 'cme_session' | 'maintenance' | 'fvg'
  name: string
  /** The fill target; the spot equivalent for CME gaps (approximate). */
  price: number
  /** Beyond the invalidation price, as a fraction of it. */
  distance_pct: number
}

export interface Invalidation {
  price: number
  rule: string
  trigger: 'trade_through' | 'close_beyond'
  gaps_beyond?: InvalidationGap[]
}

export interface TargetZone {
  zone: [number, number]
  basis: string[]
  strength: number
  confluence: string[]
  /** One per count, so the same on each of its targets. */
  window?: TimeWindow | null
}

/** When the targets might be reached: an estimate from the time the count's own waves took. */
export interface TimeWindow {
  start: string
  likely: string
  end: string
  /** The bare label of the related wave: "1", "A". */
  basis: string
}

/**
 * Of `sample_size` past counts that price decided (or closed plans), with a similar relative
 * likelihood when first shown (or made), the share that reached the first target before price broke
 * the count (or hit the stop).
 */
export interface CalibratedLikelihood {
  probability: number
  sample_size: number
  /** 95% Wilson interval. */
  low: number
  high: number
  basis: 'counts' | 'plans'
  /** Fitted on several timeframes together. */
  pooled: boolean
  timeframes: Timeframe[]
  method: 'replayed' | 'rescored'
}

export interface Scenario {
  scenario_id: string
  instrument: string
  timeframe: Timeframe
  degree: Degree
  pattern: Pattern
  direction: Direction
  position: string
  /** The position in the degree's notation, e.g. "wave 3 of (3) in progress". */
  position_notation?: string | null
  waves: Wave[]
  invalidation: Invalidation
  targets: TargetZone[]
  /** Time windows are on: a target without one has no finished wave to compare with. */
  time_windows?: boolean
  score: number
  /** A ranking among current counts on one timeframe, not a probability, until calibrated. */
  relative_confidence: number
  score_breakdown: Record<string, number>
  parent_id: string | null
  children: string[]
  as_of: string
  status?: ScenarioStatus | null
  /** 1 = the best stored count of its timeframe; null once it left the stored set. */
  rank?: number | null
  /**
   * In the stored set (the top 20 of its timeframe). False for a scenario that left it without
   * ending (it keeps its last status) and for an ended one; neither has a rank on its latest row.
   * The API always sends it; true when absent.
   */
  current?: boolean
  /** When a departed scenario left the stored set; null while it is in it and on history rows. */
  left_as_of?: string | null
  /** Only while a calibration is valid for this count; never on history rows or replays. */
  calibrated?: CalibratedLikelihood | null
}
