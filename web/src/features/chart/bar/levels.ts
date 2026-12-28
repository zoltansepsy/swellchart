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

/** Past this a level is off any chart of today's prices: the words say so. */
const FAR_PCT = 35

/** "12% away", "75% far below"; with a decimal under 10%. */
export function awayShort(price: number, close: number | null): string {
  if (close === null) return ''
  const pct = Math.abs(((price - close) / close) * 100)
  const size = formatPct(pct, pct < 10 ? 1 : 0).replace(/^\+/, '')
  return `${size} ${pct > FAR_PCT ? `far ${price < close ? 'below' : 'above'}` : 'away'}`
}

export function invalidLevel(
  s: Scenario,
  close: number | null,
  decimals: number,
  /** The last closed candle stands past it. */
  passed: boolean,
): Level {
  const price = s.invalidation.price
  const name = invalidLabel(invalidationSide(s))
  if (!hasLevel(price)) return { name, value: 'no level above zero', note: '' }
  return {
    name,
    value: formatPrice(price, decimals),
    note: passed ? 'already reached' : awayShort(price, close),
  }
}

export function targets(
  s: Scenario,
  reached: ReadonlySet<number>,
  close: number | null,
  decimals: number,
): Level[] {
  return s.targets.slice(0, MAX_TARGETS).map((_, i) => {
    const price = targetEdge(s, i)
    return {
      name: `${shortLabel('target')} ${i + 1}`,
      value: formatPrice(price, decimals),
      note: reached.has(i) ? 'already reached' : awayShort(price, close),
    }
  })
}

/** The first target not yet reached, or what stands in its place. */
export function nextTarget(
  s: Scenario,
  reached: ReadonlySet<number>,
  close: number | null,
  decimals: number,
): Level {
  const all = targets(s, reached, close, decimals)
  if (all.length === 0) return { name: shortLabel('target'), value: 'none', note: '' }
  const open = all.find((_, i) => !reached.has(i))
  if (open) return open
  const numbers = all.map((_, i) => i + 1)
  const name =
    numbers.length === 1
      ? `${shortLabel('target')} 1`
      : `Targets ${numbers.slice(0, -1).join(', ')} and ${numbers.at(-1)}`
  return { name, value: 'Already reached', note: '' }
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
