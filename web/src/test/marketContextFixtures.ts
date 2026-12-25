/**
 * Market readings for tests and stories. Every number is made up. `as_of` is the visual tests' fixed
 * clock.
 */
import type { Crowd, MarketContext, MarketPoint } from '@/lib/marketContext'

const AS_OF = '2026-12-21T15:00:00Z'
const BLOCK = 4 * 60 * 60_000

/** 30 days of 4-hour values around `mean`, ending at `last`. */
function history(mean: number, swing: number, last: number): MarketPoint[] {
  return Array.from({ length: 180 }, (_, i) => ({
    ts: new Date(Date.parse(AS_OF) - (179 - i) * BLOCK).toISOString(),
    value: i === 179 ? last : mean + swing * Math.sin(i / 9) * (1 + Math.sin(i / 23) / 2),
  }))
}

const crowd: Crowd = {
  source: 'binance',
  value: 1.24,
  long_share: 1.24 / 2.24,
  at: AS_OF,
  reading: 'normal',
  missing: null,
  error: null,
  mean: 1.24,
  history: history(1.24, 0.18, 1.24),
}

const volatility: MarketContext['volatility'] = {
  value: 51.3,
  at: AS_OF,
  reading: 'normal',
  missing: null,
  error: null,
  mean: 50.8,
  history: history(50.8, 4, 51.3),
}

export const quietMarketContext: MarketContext = { as_of: AS_OF, crowd, volatility }

export const markedMarketContext: MarketContext = {
  as_of: AS_OF,
  crowd: { ...crowd, value: 1.61, reading: 'crowded_long', history: history(1.24, 0.18, 1.61) },
  volatility: {
    ...volatility,
    value: 64.2,
    reading: 'tense',
    history: history(50.8, 4, 64.2),
  },
}

const nothing = {
  value: null,
  at: null,
  reading: null,
  error: null,
  mean: null,
  history: [],
} as const

/** The first days: a short history for one, nothing yet for the other. */
export const newMarketContext: MarketContext = {
  as_of: AS_OF,
  crowd: {
    ...crowd,
    reading: null,
    missing: 'short_history',
    history: history(1.24, 0.18, 1.24).slice(-30),
  },
  volatility: { ...nothing, history: [], missing: 'never_read' },
}

/** The exchange does not answer this server, and the volatility index is some hours behind. */
export const refusedMarketContext: MarketContext = {
  as_of: AS_OF,
  crowd: {
    ...nothing,
    history: [],
    source: 'binance',
    long_share: null,
    missing: 'never_read',
    error: 'refused',
  },
  volatility: {
    ...volatility,
    at: '2026-12-21T09:00:00Z',
    reading: null,
    missing: 'old',
    error: 'unreachable',
  },
}
