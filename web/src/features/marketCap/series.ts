import type { CapPeriod, CapTimeframe } from '@/features/marketCap/api'

export type View = 'total' | 'without-btc'

export interface Point {
  /** The period's start and the time of its last sample, in milliseconds. */
  t: number
  last: number
  usd: number
}

const HOUR = 3_600_000
export const LENGTH: Record<CapTimeframe, number> = {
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
    out.at(-1)!.push({ t, last: Date.parse(p.last_ts), usd })
    before = t
  }
  return out
}

/** Below a trillion in billions: "68.4 billion USD". */
export const amount = (usd: number): string =>
  usd < 1e12 ? `${(usd / 1e9).toFixed(1)} billion USD` : `${(usd / 1e12).toFixed(3)} trillion USD`

/** Three or four round values between the two, for the lines behind the chart. */
export function gridValues(low: number, high: number): number[] {
  if (high <= low) return [low]
  const power = 10 ** Math.floor(Math.log10((high - low) / 4))
  const within = (times: number) => {
    const step = times * power
    const first = Math.ceil(low / step)
    const count = Math.max(0, Math.floor(high / step) - first + 1)
    return Array.from({ length: count }, (_, i) => (first + i) * step)
  }
  // The roundest step that gives three or four lines.
  const steps = [1, 10, 2, 20, 5, 50, 2.5, 25, 3, 30, 4, 40, 1.5, 15, 6, 8]
  return steps.map(within).find((v) => v.length === 3 || v.length === 4) ?? within(10).slice(0, 4)
}

/** A round value beside its line: "2.5 T", "750 B". */
export const gridLabel = (usd: number): string =>
  usd < 1e12 ? `${+(usd / 1e9).toFixed(1)} B` : `${+(usd / 1e12).toFixed(3)} T`

// Every time on this screen is UTC, and says so where it names a time of day.
const utc = (options: Intl.DateTimeFormatOptions) =>
  new Intl.DateTimeFormat('en-GB', { ...options, timeZone: 'UTC' })
const date = utc({ day: 'numeric', month: 'short', year: 'numeric' })
const dayMonth = utc({ day: 'numeric', month: 'short' })
const monthYear = utc({ month: 'short', year: 'numeric' })
const clock = utc({ hour: '2-digit', minute: '2-digit', hourCycle: 'h23' })

export const dayName = (t: number): string => date.format(t)

/** "27 Dec, 14:05 UTC". */
export const stamp = (t: number): string => `${dayMonth.format(t)}, ${clock.format(t)} UTC`

/** "27 Dec 2026, 14:05 UTC". */
export const fullStamp = (t: number): string => `${date.format(t)}, ${clock.format(t)} UTC`

export function periodName(t: number, tf: CapTimeframe): string {
  if (tf === '1w') return `Week from ${date.format(t)}`
  return tf === '1d' ? date.format(t) : fullStamp(t)
}

/** A date under the line, as fine as the time shown calls for. */
export function axisDate(t: number, span: number): string {
  if (span <= 2 * LENGTH['1d']) return clock.format(t)
  return span <= 300 * LENGTH['1d'] ? dayMonth.format(t) : monthYear.format(t)
}
