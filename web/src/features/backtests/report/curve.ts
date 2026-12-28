/** The running total, in times the risk, over the closed trades. Pure. */
import { countText, dayText, rText, type CurveTrades } from '@/lib/backtests'
import type { Timeframe } from '@/lib/contract'
import type { SetupType } from '@/lib/plans'

export interface CurvePoint {
  /** The exit, in milliseconds. */
  t: number
  r: number
  total: number
  /** Closed trades up to and including this one. */
  n: number
  proxy: boolean
}

export interface CurveFilter {
  setup: SetupType | 'all'
  timeframe: Timeframe | 'all'
}

export function buildCurve(trades: CurveTrades, filter: CurveFilter): CurvePoint[] {
  const out: CurvePoint[] = []
  let total = 0
  trades.exit_at.forEach((at, i) => {
    if (filter.setup !== 'all' && trades.setup_type[i] !== filter.setup) return
    if (filter.timeframe !== 'all' && trades.timeframe[i] !== filter.timeframe) return
    total += trades.r[i]!
    out.push({ t: at * 1000, r: trades.r[i]!, total, n: out.length + 1, proxy: trades.proxy[i]! })
  })
  return out
}

export interface CurveSummary {
  n: number
  total: number
  /** The largest fall of the running total. */
  drop: number
  /** The peak it fell from; null: the start, or no drop. */
  dropFrom: number | null
  dropTo: number | null
}

export function summary(points: readonly CurvePoint[]): CurveSummary {
  let peak = 0
  let peakAt: number | null = null
  let drop = 0
  let dropFrom: number | null = null
  let dropTo: number | null = null
  for (const p of points) {
    if (p.total > peak) {
      peak = p.total
      peakAt = p.t
    }
    if (peak - p.total > drop) {
      drop = peak - p.total
      dropFrom = peakAt
      dropTo = p.t
    }
  }
  return { n: points.length, total: points.at(-1)?.total ?? 0, drop, dropFrom, dropTo }
}

export interface YearTotal {
  year: number
  closed: number
  r: number
  total: number
}

export function byYear(points: readonly CurvePoint[]): YearTotal[] {
  const out: YearTotal[] = []
  for (const p of points) {
    const year = new Date(p.t).getUTCFullYear()
    let last = out.at(-1)
    if (last?.year !== year) {
      last = { year, closed: 0, r: 0, total: 0 }
      out.push(last)
    }
    last.closed += 1
    last.r += p.r
    last.total = p.total
  }
  return out
}

/** Keeps the first, last, lowest and highest point of each pixel column, in order. */
export function thinOut(
  points: readonly CurvePoint[],
  column: (t: number) => number,
): CurvePoint[] {
  const out: CurvePoint[] = []
  let start = 0
  while (start < points.length) {
    const col = column(points[start]!.t)
    let end = start
    let low = start
    let high = start
    while (end + 1 < points.length && column(points[end + 1]!.t) === col) {
      end += 1
      if (points[end]!.total < points[low]!.total) low = end
      if (points[end]!.total > points[high]!.total) high = end
    }
    for (const i of [...new Set([start, low, high, end])].sort((a, b) => a - b)) {
      out.push(points[i]!)
    }
    start = end + 1
  }
  return out
}

/** The point nearest in time, by binary search; null when there are none. */
export function nearest(points: readonly CurvePoint[], t: number): CurvePoint | null {
  if (!points.length) return null
  let low = 0
  let high = points.length - 1
  while (low < high) {
    const mid = (low + high) >> 1
    if (points[mid]!.t < t) low = mid + 1
    else high = mid
  }
  const after = points[low]!
  const before = points[low - 1]
  return before && t - before.t <= after.t - t ? before : after
}

interface Band {
  from: number
  to: number
}

/** Runs of months without data ("YYYY-MM"), as time spans. */
export function missingBands(months: readonly string[]): Band[] {
  const out: Band[] = []
  for (const month of [...months].sort()) {
    const [y, m] = month.split('-').map(Number)
    const from = Date.UTC(y!, m! - 1, 1)
    const to = Date.UTC(y!, m!, 1)
    const last = out.at(-1)
    if (last && last.to === from) last.to = to
    else out.push({ from, to })
  }
  return out
}

/** `end`: the run's range end, after which trades it opened can still close. */
export function curveSentence(points: readonly CurvePoint[], end?: number): string {
  const s = summary(points)
  const drop =
    s.drop > 0 && s.dropTo !== null
      ? `worst drop ${s.drop.toFixed(2)} ${s.dropFrom === null ? `up to ${dayText(s.dropTo)}` : `from ${dayText(s.dropFrom)} to ${dayText(s.dropTo)}`}`
      : 'no drop'
  const late = end === undefined ? 0 : points.filter((p) => p.t >= end).length
  const after = late ? ` ${countText(late, 'trade')} closed after the run’s range ended.` : ''
  return `Running total in times the risk over ${countText(s.n, 'closed trade')}: ends at ${rText(s.total)}, ${drop}.${after}`
}
