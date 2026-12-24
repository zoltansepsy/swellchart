/**
 * Made-up matches for stories and tests: two orders of a long on the Bybit perpetual. Times are
 * relative to now, which stories and screenshots hold still.
 */
import type { QueryClient } from '@tanstack/react-query'

import { matchKeys } from '@/features/matches/queries'
import type { Match, MatchFill, Matches } from '@/lib/matches'
import { ago, seedAccount, type SeedAccount } from '@/test/accountFixtures'

const HOUR = 3_600_000

export function matchFill(changes: Partial<MatchFill> = {}): MatchFill {
  return {
    exec_id: 'a',
    order_id: 'o-1',
    qty: 0.05,
    price: 101_200,
    ts: ago(6 * HOUR),
    linked: false,
    ...changes,
  }
}

/** Order 1: 0.05 @ 101,200 and 0.03 @ 101,250 (average 101,218.75). */
export const firstOrder = (linked = false): MatchFill[] => [
  matchFill({ linked }),
  matchFill({ exec_id: 'b', qty: 0.03, price: 101_250, ts: ago(6 * HOUR - 60_000), linked }),
]

/** Order 2: 0.04 @ 101,400. With order 1: 101,279.166… for 0.12. */
export const secondOrder = (linked = false): MatchFill =>
  matchFill({
    exec_id: 'c',
    order_id: 'o-2',
    qty: 0.04,
    price: 101_400,
    ts: ago(5 * HOUR),
    linked,
  })

export const exitFill = (changes: Partial<MatchFill> = {}): MatchFill =>
  matchFill({
    exec_id: 'x',
    order_id: 'o-9',
    qty: 0.12,
    price: 104_000,
    ts: ago(HOUR),
    ...changes,
  })

/** A proposal: one order, 0.08 BTC. */
export function match(changes: Partial<Match> = {}): Match {
  return {
    plan_id: 101,
    state: 'proposed',
    instrument: 'BTCUSDT@bybit-perp',
    side: 'long',
    qty: 0.08,
    fills: firstOrder(),
    exit_fills: [],
    opened_at: ago(6 * HOUR),
    fill_price: 101_218.75,
    exit_price: null,
    closed_at: null,
    notes: null,
    other_plans: [],
    ...changes,
  }
}

/** A proposal of both orders. */
export const twoOrders = (changes: Partial<Match> = {}): Match =>
  match({
    qty: 0.12,
    fills: [...firstOrder(), secondOrder()],
    fill_price: 101_279.16666666667,
    ...changes,
  })

/** Order 1 is confirmed; order 2 has arrived since. */
export const updateMatch = (changes: Partial<Match> = {}): Match =>
  twoOrders({
    state: 'update',
    plan_id: 103,
    fills: [...firstOrder(true), secondOrder()],
    notes: 'Filled in one go; stop is in.',
    ...changes,
  })

/** Confirmed while open; the position is closed now. */
export const closedMatch = (changes: Partial<Match> = {}): Match =>
  updateMatch({
    fills: [...firstOrder(true), secondOrder(true)],
    exit_fills: [exitFill()],
    exit_price: 104_000,
    closed_at: ago(HOUR),
    ...changes,
  })

export const confirmedMatch = (changes: Partial<Match> = {}): Match =>
  updateMatch({
    state: 'confirmed',
    fills: [...firstOrder(true), secondOrder(true)],
    ...changes,
  })

export const matchList = (matches: Match[], changes: Partial<Matches> = {}): Matches => ({
  matches,
  none: [],
  complete_to: ago(2 * 60_000),
  stale: false,
  ...changes,
})

/** A connected account and its matches. */
export function seedMatches(
  client: QueryClient,
  matches: Match[],
  { account, ...changes }: Partial<Matches> & { account?: SeedAccount['account'] } = {},
) {
  seedAccount(client, account ? { account } : {})
  client.setQueryData(matchKeys.list, matchList(matches, changes))
}
