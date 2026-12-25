/**
 * The trend filter (GET /trend-filter and /trend-filter/history). Mirrors
 * backend/src/swellchart/api/trend.py; change both together. Times are ISO strings, scores, limits
 * and volatilities fractions. It is risk control for longs, not a trade signal.
 */
import { api } from '@/lib/api'

export interface TrendState {
  /** The UTC day the newest candle opened. */
  day: string
  /** When that candle had closed. */
  known_at: string
  close: number
  score: number
  votes_up: number
  volatility: number
  size_limit: number
}

export interface TrendFilter {
  instrument: string
  look_back_days: number[]
  volatility_days: number
  target_volatility: number
  change_band: number
  needed_candles: number
  /** Null: not enough history yet. */
  state: TrendState | null
  stale: boolean
}

export interface TrendRun {
  known_from: string
  score: number
  size_limit: number
}

export interface TrendHistory {
  instrument: string
  through: string | null
  runs: TrendRun[]
}

export const fetchTrendFilter = (signal?: AbortSignal) =>
  api<TrendFilter>('/trend-filter', { signal })

export const fetchTrendHistory = (signal?: AbortSignal) =>
  api<TrendHistory>('/trend-filter/history', { signal })
