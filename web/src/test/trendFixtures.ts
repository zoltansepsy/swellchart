/** The trend filter's answers for tests and stories. */
import type { QueryClient } from '@tanstack/react-query'

import { queryKeys } from '@/lib/queryKeys'
import type { TrendFilter, TrendState } from '@/lib/trendFilter'

const state: TrendState = {
  day: '2026-12-24',
  known_at: '2026-12-25T00:00:00Z',
  close: 104_250,
  score: 1,
  votes_up: 4,
  volatility: 0.48,
  size_limit: 0.62,
}

const up: TrendFilter = {
  instrument: 'BTCUSD@bitstamp-spot',
  look_back_days: [20, 40, 80, 160],
  volatility_days: 30,
  target_volatility: 0.3,
  change_band: 0.05,
  needed_candles: 161,
  state,
  stale: false,
}

export const trendStates = {
  up,
  half: { ...up, state: { ...state, score: 0.5, votes_up: 3, size_limit: 0.31 } },
  flat: { ...up, state: { ...state, score: 0, votes_up: 1, size_limit: 0 } },
  stale: { ...up, stale: true },
  notReady: { ...up, state: null },
} satisfies Record<string, TrendFilter>

export function seedTrend(client: QueryClient, data: TrendFilter = trendStates.up) {
  client.setQueryData([...queryKeys.trendFilter, 'state'], data)
}
