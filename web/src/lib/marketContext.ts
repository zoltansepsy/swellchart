/**
 * Crowd positioning and implied volatility (GET /market-context): context beside the analysis,
 * never a signal. Mirrors backend/src/swellchart/api/market_context.py; change both together.
 */
import { api } from '@/lib/api'

export type RatioSource = 'binance' | 'bybit'

export interface MarketPoint {
  ts: string
  value: number
}

/** Why there is no word. */
export type MissingReading = 'never_read' | 'old' | 'short_history'

/** Why the last try to read the source failed. */
export type SourceError = 'refused' | 'unreachable' | 'changed'

export interface MarketReading<Word extends string> {
  value: number | null
  /** The moment the value describes. */
  at: string | null
  reading: Word | null
  missing: MissingReading | null
  error: SourceError | null
  /** Of the last 30 days. */
  mean: number | null
  /** The last value of each 4 hours of those 30 days. */
  history: MarketPoint[]
}

export type CrowdWord = 'crowded_long' | 'normal' | 'crowded_short'
export type VolatilityWord = 'calm' | 'normal' | 'tense'

export interface Crowd extends MarketReading<CrowdWord> {
  source: RatioSource
  long_share: number | null
}

export interface MarketContext {
  as_of: string
  /** `value` is the number of accounts long for each account short. */
  crowd: Crowd
  /** Deribit's BTC volatility index. */
  volatility: MarketReading<VolatilityWord>
}

export const fetchMarketContext = (signal?: AbortSignal) =>
  api<MarketContext>('/market-context', { signal })
