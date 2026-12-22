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
}

export interface Invalidation {
  price: number
  rule: string
  trigger: 'trade_through' | 'close_beyond'
}

export interface TargetZone {
  zone: [number, number]
  basis: string[]
  strength: number
  confluence: string[]
}

export interface Scenario {
  scenario_id: string
  instrument: string
  timeframe: Timeframe
  degree: Degree
  pattern: Pattern
  direction: Direction
  position: string
  waves: Wave[]
  invalidation: Invalidation
  targets: TargetZone[]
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
   * In the stored set (the top 20 of its timeframe). False once the scenario left it without
   * ending: it keeps its last status and has no rank. The API always sends it; true when absent.
   */
  current?: boolean
}
