/** The levels of the chosen count, as row 7 and Details give them. Pure. */
import { invalidLabel, shortLabel } from '@/features/help/terms'
import { invalidationSide, MAX_TARGETS, targetEdge } from '@/features/scenarios/chart/drawing'
import { hasLevel } from '@/features/scenarios/format'
import type { Scenario } from '@/lib/contract'
import { formatPct, formatPrice } from '@/lib/format'

export interface Level {
  name: string
  value: string
  note: string
}

/** "75% above the price", "3.3% below the price"; `short` leaves out "the price". */
export function awayShort(price: number, close: number | null, short = false): string {
  if (close === null) return ''
  const pct = ((price - close) / close) * 100
  const size = formatPct(Math.abs(pct), Math.abs(pct) < 10 ? 1 : 0).replace(/^\+/, '')
  if (Number(size.slice(0, -1)) === 0) return 'at the price'
  return `${size} ${pct > 0 ? 'above' : 'below'}${short ? '' : ' the price'}`
}

/** "Target 1", "Targets 1 and 2": the first `count` of them. */
export function targetsName(count: number): string {
  const numbers = Array.from({ length: count }, (_, i) => i + 1)
  return count === 1
    ? `${shortLabel('target')} 1`
    : `Targets ${numbers.slice(0, -1).join(', ')} and ${numbers.at(-1)}`
}

export function invalidLevel(
  s: Scenario,
  close: number | null,
  decimals: number,
  /** The last closed candle stands past it. */
  passed: boolean,
  short = false,
): Level {
  const price = s.invalidation.price
  const name = invalidLabel(invalidationSide(s))
  if (!hasLevel(price)) return { name, value: 'no level above zero', note: '' }
  return {
    name,
    value: formatPrice(price, decimals),
    note: passed ? 'already reached' : awayShort(price, close, short),
  }
}

export function targets(
  s: Scenario,
  reached: ReadonlySet<number>,
  close: number | null,
  decimals: number,
  short = false,
): Level[] {
  return s.targets.slice(0, MAX_TARGETS).map((_, i) => {
    const price = targetEdge(s, i)
    return {
      name: `${shortLabel('target')} ${i + 1}`,
      value: formatPrice(price, decimals),
      note: reached.has(i) ? 'already reached' : awayShort(price, close, short),
    }
  })
}

/** The first target not yet reached, or what stands in its place. */
export function nextTarget(
  s: Scenario,
  reached: ReadonlySet<number>,
  close: number | null,
  decimals: number,
  short = false,
): Level {
  const all = targets(s, reached, close, decimals, short)
  if (all.length === 0) return { name: shortLabel('target'), value: 'none', note: '' }
  const open = all.find((_, i) => !reached.has(i))
  if (open) return open
  return { name: targetsName(all.length), value: 'Already reached', note: '' }
}

const RANKS = ['first', 'second', 'third', 'fourth', 'fifth']

/** 6th, 21st, 22nd. */
function ordinal(n: number): string {
  const tail = n % 100 >= 11 && n % 100 <= 13 ? 0 : n % 10
  return `${n}${['th', 'st', 'nd', 'rd'][tail] ?? 'th'}`
}

/** "Ranked first with". */
export const rankedName = (rank: number | null | undefined) =>
  rank ? `Ranked ${RANKS[rank - 1] ?? ordinal(rank)} with` : 'Ranked with'
