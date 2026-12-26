import type { Tone } from '@/features/chart/overlays/types'
import type { Invalidation, Pattern, Scenario, ScenarioStatus } from '@/lib/contract'
import { formatPrice } from '@/lib/format'

const PATTERN_NAMES: Record<Pattern, string> = {
  impulse: 'Impulse',
  zigzag: 'Zigzag',
  flat: 'Flat',
  leading_diagonal: 'Leading diagonal',
  ending_diagonal: 'Ending diagonal',
  contracting_triangle: 'Contracting triangle',
  combination: 'Combination',
}

export function patternName(p: Pattern): string {
  return PATTERN_NAMES[p]
}

/** "Impulse up". */
export function scenarioTitle(s: Scenario): string {
  return `${patternName(s.pattern)} ${s.direction}`
}

/** The count's name with its place: "Main count: impulse up", "Count 3: flat down". */
export function countTitle(s: Scenario, rank = s.rank): string {
  if (rank === null || rank === undefined) return scenarioTitle(s)
  const name = `${patternName(s.pattern).toLowerCase()} ${s.direction}`
  return `${rank === 1 ? 'Main count' : `Count ${rank}`}: ${name}`
}

/** Render with aria-hidden: the title already says the direction. */
export const DIRECTION_ARROW = { up: '↑', down: '↓' } as const

const STATUS_LABELS: Record<ScenarioStatus, string> = {
  active: 'Active',
  candidate: 'Candidate',
  target_hit: 'Target hit',
  completed: 'Completed',
  invalidated: 'Invalidated',
  superseded: 'Superseded',
}

export function statusLabel(s: ScenarioStatus | null | undefined): string {
  return s ? STATUS_LABELS[s] : '—'
}

export function likelihoodText(c: number): string {
  return c < 0.005 ? '<1%' : `${Math.round(c * 100)}%`
}

export function triggerWord(t: Invalidation['trigger']): string {
  return t === 'close_beyond' ? 'close beyond' : 'trade through'
}

export function toneForRank(rank: number | null | undefined): Tone {
  return rank !== null && rank !== undefined && rank >= 1 && rank <= 5
    ? (`scenario-${rank}` as Tone)
    : 'accent'
}

export type RankIndex = 1 | 2 | 3 | 4 | 5

/** Static class names, so Tailwind sees them. */
export const SCENARIO_TEXT: Record<RankIndex, string> = {
  1: 'text-scenario-1',
  2: 'text-scenario-2',
  3: 'text-scenario-3',
  4: 'text-scenario-4',
  5: 'text-scenario-5',
}
export const SCENARIO_BG: Record<RankIndex, string> = {
  1: 'bg-scenario-1',
  2: 'bg-scenario-2',
  3: 'bg-scenario-3',
  4: 'bg-scenario-4',
  5: 'bg-scenario-5',
}

export function isTopRank(rank: number | null | undefined): rank is RankIndex {
  return rank !== null && rank !== undefined && rank >= 1 && rank <= 5
}

/** Index of the wave in progress (the first unconfirmed one), or -1 for a complete count. */
export function inProgressIndex(s: Scenario): number {
  return s.waves.findIndex((w) => w.confirmed === false)
}

/**
 * A linear count's invalidation can be at or below zero (wave B of an upward flat or triangle):
 * price cannot break that count, so these words stand wherever the level would be shown.
 */
export const NO_LEVEL = 'no level above zero'

export function hasLevel(price: number): boolean {
  return price > 0
}

/** The invalidation level as text. */
export function levelText(price: number, decimals: number): string {
  return hasLevel(price) ? formatPrice(price, decimals) : NO_LEVEL
}

/** Percent distance from `ref` to `level`: positive when the level is above. */
export function pctFrom(level: number, ref: number): number {
  return ((level - ref) / ref) * 100
}
