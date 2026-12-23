/**
 * Market data from the API (GET /instruments, GET /candles) and feed `health` events.
 * Mirrors backend/src/swellchart/api/market.py and swellchart/data/health.py; change both together.
 */
import type { Timeframe } from '@/lib/contract'

export type InstrumentKind = 'spot' | 'perp' | 'future' | 'continuous'
export type CandleTimeframe = '1m' | Timeframe
export type FeedState = 'live' | 'stale'

export interface Instrument {
  key: string
  symbol: string
  venue: string
  kind: InstrumentKind
  tick_size: number
  multiplier: number
  /** null: no live feed recorded yet. */
  feed_status: FeedState | null
  last_bar_close: string | null
  /** How late the source is; null for an exchange feed or no feed. */
  delay_seconds: number | null
}

export interface Candle {
  ts_open: string
  o: number
  h: number
  l: number
  c: number
  v: number
  contract_symbol: string | null
  is_spike: boolean
}

export interface CandlePage {
  instrument: string
  tf: CandleTimeframe
  /** Oldest first. */
  candles: Candle[]
  /** Older bars exist before the first one returned. */
  has_more: boolean
}

/** Payload of an `event` row with type 'health' about a feed. */
export interface FeedHealthEvent {
  kind: 'feed'
  instrument: string
  status: FeedState
  last_bar_close: string
  since: string
  /** Not in events written before the delay was recorded. */
  delay_seconds?: number | null
}
