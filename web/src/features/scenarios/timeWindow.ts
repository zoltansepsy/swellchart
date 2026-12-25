import { degreeLabel } from '@/features/scenarios/notation'
import type { Degree, Timeframe, TimeWindow } from '@/lib/contract'

export const NO_WINDOW = 'No time window: no finished wave to compare with.'
export const WINDOW_NOTE =
  "Time windows are estimates from how long the count's own waves took, not a promise."

function day(date: Date, year: boolean, timeZone: string | undefined): string {
  return new Intl.DateTimeFormat('en-GB', {
    timeZone,
    day: 'numeric',
    month: 'short',
    year: year ? 'numeric' : undefined,
  }).format(date)
}

const clock = (date: Date, timeZone: string | undefined) =>
  new Intl.DateTimeFormat('en-GB', {
    timeZone,
    hour: '2-digit',
    minute: '2-digit',
    hourCycle: 'h23',
  }).format(date)

// Where dates alone say nothing: bars below a day, or a window under two days long.
const INTRADAY: ReadonlySet<Timeframe> = new Set<Timeframe>(['15m', '1h', '4h'])
const TWO_DAYS_MS = 2 * 24 * 60 * 60 * 1000

const yearOf = (date: Date, timeZone: string | undefined) =>
  new Intl.DateTimeFormat('en-GB', { timeZone, year: 'numeric' }).format(date)

/**
 * "12 Mar – 4 Aug 2026, most likely around 8 May (0.618–1.618 × wave (1))", or once past "The
 * time window ended on 4 Aug 2026." A date carries its year only where it differs from the end's.
 * Below the daily timeframe, and for a window under two days, each date has its clock time too.
 */
export function windowText(
  window: TimeWindow,
  degree: Degree,
  timeframe: Timeframe,
  now: Date = new Date(),
  timeZone?: string,
): string {
  const start = new Date(window.start)
  const likely = new Date(window.likely)
  const end = new Date(window.end)
  const timed = INTRADAY.has(timeframe) || end.getTime() - start.getTime() < TWO_DAYS_MS
  const at = (d: Date, withYear: boolean) =>
    timed ? `${day(d, withYear, timeZone)} ${clock(d, timeZone)}` : day(d, withYear, timeZone)
  if (now.getTime() > end.getTime()) return `The time window ended on ${at(end, true)}.`
  const year = yearOf(end, timeZone)
  const short = (d: Date) => at(d, yearOf(d, timeZone) !== year)
  return (
    `${short(start)} – ${at(end, true)}, most likely around ${short(likely)} ` +
    `(0.618–1.618 × wave ${degreeLabel(window.basis, degree)})`
  )
}
