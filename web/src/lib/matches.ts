/**
 * Matching Bybit fills to trade plans (GET and POST /matches; spec: Bybit account sync). Mirrors
 * backend/src/swellchart/api/matches.py; change both together.
 *
 * The notification tray reads this file, so it imports nothing from features/.
 */
import { api } from '@/lib/api'
import { WRITE_TIMEOUT_MS, type Plan } from '@/lib/plans'
import type { Side } from '@/lib/sizing'

/**
 * `proposed`: nothing is stored yet. `update`: confirmed before, and the fills now say more (more
 * entry fills, or the position is closed). `confirmed`: as stored. `none`: the member said these
 * belong to none of their plans.
 */
export type MatchState = 'proposed' | 'update' | 'confirmed' | 'none'

export interface MatchFill {
  exec_id: string
  order_id: string
  /** How much of the fill opened, or closed, this trade. */
  qty: number
  price: number
  ts: string
  /** Already part of the stored match. */
  linked: boolean
}

export interface Match {
  /** null only for `none`. */
  plan_id: number | null
  state: MatchState
  instrument: string
  side: Side
  qty: number
  /** The entry, oldest first: what a confirmation names. */
  fills: MatchFill[]
  /** What closed it; empty without an exit price. */
  exit_fills: MatchFill[]
  opened_at: string
  fill_price: number
  exit_price: number | null
  closed_at: string | null
  notes: string | null
  /** Plans these fills could belong to as well, best first. */
  other_plans: number[]
}

export interface Matches {
  /** Newest first. */
  matches: Match[]
  /** Trades without a plan that a plan in their `other_plans` can still take. */
  none: Match[]
  complete_to: string | null
  stale: boolean
}

/** "None of my plans" takes no exit fills, prices or notes: the API refuses them. */
export type MatchIn =
  | { plan_id: null; fills: string[] }
  | {
      plan_id: number
      fills: string[]
      exit_fills: string[]
      fill_price: number
      exit_price: number | null
      notes: string | null
    }

export interface MatchChanged {
  plan: Plan | null
  /** The plan that lost its match. */
  left: Plan | null
}

export const fetchMatches = (signal?: AbortSignal) => api<Matches>('/matches', { signal })

export const postMatch = (body: MatchIn) =>
  api<MatchChanged>('/matches', {
    method: 'POST',
    body: JSON.stringify(body),
    signal: AbortSignal.timeout(WRITE_TIMEOUT_MS),
  })
