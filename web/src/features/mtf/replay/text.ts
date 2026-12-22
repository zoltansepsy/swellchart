import { formatBarTime } from '@/features/chart/timeFormat'
import type { Timeframe } from '@/lib/contract'

const WEEKDAY = new Intl.DateTimeFormat('en-GB', { weekday: 'short', timeZone: 'UTC' })

/** "Mon 21 Dec 2026 14:00 UTC": a replay time, always in UTC (1d and 1w steps give the date). */
export function replayTimeText(seconds: number, stepTf: Timeframe): string {
  const day = WEEKDAY.format(new Date(seconds * 1000))
  const text = formatBarTime(seconds, stepTf, 'UTC')
  return stepTf === '1d' || stepTf === '1w' ? `${day} ${text}` : `${day} ${text} UTC`
}

/** The legend's status in place of "Live": which bars the chart holds. */
export function replayLabel(seconds: number, stepTf: Timeframe): string {
  return `Replay: bars up to ${replayTimeText(seconds, stepTf)}`
}
