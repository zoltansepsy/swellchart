import { TickMarkType } from 'lightweight-charts'

import type { Timeframe } from '@/lib/contract'

export const INTRADAY: ReadonlySet<Timeframe> = new Set<Timeframe>(['15m', '1h', '4h'])

/** Daily and weekly bars are labelled by their UTC date so a bar keeps its own date everywhere. */
export function usesUtcDates(tf: Timeframe): boolean {
  return !INTRADAY.has(tf)
}

const formatters = new Map<string, Intl.DateTimeFormat>()

/** One formatter per zone and option set: building one per label is the app's costliest step. */
function parts(seconds: number, timeZone: string | undefined, options: Intl.DateTimeFormatOptions) {
  const id = `${timeZone ?? ''}|${JSON.stringify(options)}`
  let format = formatters.get(id)
  if (!format) {
    format = new Intl.DateTimeFormat('en-GB', { timeZone, ...options })
    formatters.set(id, format)
  }
  return format.format(new Date(seconds * 1000))
}

const time = { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' } as const

/** "21 Dec 2026" for dates, "21 Dec 2026 14:00" for intraday bars. */
export function formatBarTime(seconds: number, tf: Timeframe, timeZone?: string): string {
  if (usesUtcDates(tf)) {
    return parts(seconds, 'UTC', { day: 'numeric', month: 'short', year: 'numeric' })
  }
  const date = parts(seconds, timeZone, { day: 'numeric', month: 'short', year: 'numeric' })
  return `${date} ${parts(seconds, timeZone, time)}`
}

/** Time-axis tick labels, by the kind of boundary the tick marks. */
export function formatTick(
  seconds: number,
  type: TickMarkType,
  tf: Timeframe,
  timeZone?: string,
): string {
  const zone = usesUtcDates(tf) ? 'UTC' : timeZone
  switch (type) {
    case TickMarkType.Year:
      return parts(seconds, zone, { year: 'numeric' })
    case TickMarkType.Month:
      return parts(seconds, zone, { month: 'short' })
    case TickMarkType.DayOfMonth:
      return parts(seconds, zone, { day: 'numeric', month: 'short' })
    case TickMarkType.Time:
    case TickMarkType.TimeWithSeconds:
      return parts(seconds, zone, time)
  }
}
