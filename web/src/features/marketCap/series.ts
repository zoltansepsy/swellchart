import type { CapPeriod, CapTimeframe } from '@/features/marketCap/api'
import { formatClock } from '@/lib/format'

export type View = 'total' | 'without-btc'

export interface Point {
  /** The period's start, in milliseconds. */
  t: number
  usd: number
}

const HOUR = 3_600_000
const LENGTH: Record<CapTimeframe, number> = {
  '15m': HOUR / 4,
  '1h': HOUR,
  '4h': 4 * HOUR,
  '1d': 24 * HOUR,
  '1w': 7 * 24 * HOUR,
}

/** Null where the source gave no share of Bitcoin, which "without Bitcoin" needs. */
export function valueOf(p: CapPeriod, view: View): number | null {
  if (view === 'total') return p.total_usd
  return p.btc_percent === null ? null : p.total_usd * (1 - p.btc_percent / 100)
}

/** The line's unbroken parts: a period without a sample, or without a value, ends one. */
export function runs(periods: readonly CapPeriod[], tf: CapTimeframe, view: View): Point[][] {
  const out: Point[][] = []
  let before = -Infinity
  for (const p of periods) {
    const usd = valueOf(p, view)
    if (usd === null) continue
    const t = Date.parse(p.ts)
    if (t - before > 1.5 * LENGTH[tf]) out.push([])
    out.at(-1)!.push({ t, usd })
    before = t
  }
  return out
}

export const trillions = (usd: number): string => `${(usd / 1e12).toFixed(3)} trillion USD`

const day = new Intl.DateTimeFormat('en-GB', { dateStyle: 'medium', timeZone: 'UTC' })

/** A day or a week is named by its date; a shorter period by its local time too. */
export function periodName(t: number, tf: CapTimeframe): string {
  return tf === '1d' || tf === '1w' ? day.format(t) : formatClock(new Date(t).toISOString())
}
