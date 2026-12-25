/** The trend filter's history as spans of bars for the strip under the chart. */
import { isFlat, limitText, utcDay } from '@/features/trend/text'
import type { TrendHistory, TrendRun } from '@/lib/trendFilter'

/** By the trend score: flat (no size), half (any score below 1) or full. */
export type StripLevel = 'flat' | 'half' | 'full'

export type StripTimeframe = '1d' | '1w'

/** Bar open times in seconds; `to` is exclusive. */
export interface StripSpan {
  from: number
  to: number
  level: StripLevel
}

const DAY = 86_400

/** The open time of the daily or weekly bar that holds a time. Weeks start on Monday, UTC. */
export function barStart(seconds: number, timeframe: StripTimeframe): number {
  const day = Math.floor(seconds / DAY)
  // Day 0, 1 January 1970, was a Thursday.
  return (timeframe === '1d' ? day : Math.floor((day + 3) / 7) * 7 - 3) * DAY
}

const levelOf = (run: TrendRun): StripLevel =>
  isFlat(run.size_limit) ? 'flat' : run.score === 1 ? 'full' : 'half'

const seconds = (iso: string) => Date.parse(iso) / 1000

/**
 * Oldest first. A daily bar shows what was known when it opened, a weekly bar what was in force at
 * its last day: of two runs that start in one bar, the later one wins.
 */
export function stripSpans(history: TrendHistory, timeframe: StripTimeframe): StripSpan[] {
  if (!history.through) return []
  const starts: { from: number; level: StripLevel }[] = []
  for (const run of history.runs) {
    const from = barStart(seconds(run.known_from), timeframe)
    if (starts.at(-1)?.from === from) starts.pop()
    const level = levelOf(run)
    if (starts.at(-1)?.level !== level) starts.push({ from, level })
  }
  const step = timeframe === '1d' ? DAY : 7 * DAY
  const end = barStart(seconds(history.through), timeframe) + step
  return starts.map(({ from, level }, i) => ({ from, to: starts[i + 1]?.from ?? end, level }))
}

/** For screen readers: the newest state, and since when it has been flat or not. */
export function stripSummary(history: TrendHistory): string | null {
  const { through, runs } = history
  const newest = runs.at(-1)
  if (!through || !newest) return null
  const flat = isFlat(newest.size_limit)
  const since = runs.findLastIndex((run) => isFlat(run.size_limit) !== flat) + 1
  const state = flat ? 'flat' : 'up'
  const then = flat ? 'stand aside on the long side' : `size limit ${limitText(newest.size_limit)}`
  return `Trend filter: ${state} since ${utcDay(runs[since]!.known_from)}, ${then}, as of ${utcDay(through)}.`
}
