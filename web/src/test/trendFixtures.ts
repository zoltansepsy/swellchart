/** The trend filter's answers for tests and stories. */
import type { QueryClient } from '@tanstack/react-query'

import { queryKeys } from '@/lib/queryKeys'
import type { TrendFilter, TrendHistory, TrendState } from '@/lib/trendFilter'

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

const run = (day: string, score: number, size_limit: number) => ({
  known_from: `${day}T00:00:00Z`,
  score,
  size_limit,
})

/** Flat, half and full in turn, over the chart fixtures' last months. */
export const trendHistory: TrendHistory = {
  instrument: 'BTCUSD@bitstamp-spot',
  through: '2026-12-21T00:00:00Z',
  runs: [
    run('2026-01-05', 0, 0),
    run('2026-04-15', 0.5, 0.31),
    run('2026-06-10', 1, 0.58),
    run('2026-08-20', 1, 0.66),
    run('2026-09-14', 0, 0),
    run('2026-10-20', 0.5, 0.35),
    run('2026-11-12', 1, 0.62),
  ],
}

/** Flat on the day the plan fixtures were made (21 Dec), up again since. */
export const flatWhenPlanned: TrendHistory = {
  instrument: 'BTCUSD@bitstamp-spot',
  through: '2026-12-25T00:00:00Z',
  runs: [run('2026-12-01', 0, 0), run('2026-12-23', 1, 0.62)],
}

export function seedTrendHistory(client: QueryClient, history: TrendHistory = trendHistory) {
  client.setQueryData([...queryKeys.trendFilter, 'history'], history)
}

/** Answers that show nothing on a plan, for tests that count the calls a card makes. */
export function seedNoTrend(client: QueryClient) {
  seedTrend(client, trendStates.notReady)
  seedTrendHistory(client, { instrument: 'BTCUSD@bitstamp-spot', through: null, runs: [] })
}
