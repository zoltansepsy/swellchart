import { formatBarTime } from '@/features/chart/timeFormat'
import type { Timeframe } from '@/lib/contract'

const WEEKDAY = new Intl.DateTimeFormat('en-GB', { weekday: 'short', timeZone: 'UTC' })
const DAY = 86_400
const WEEK = 7 * DAY
/** The epoch was a Thursday; weekly bars open on Monday. */
const MONDAY = 4 * DAY

/** 1d and 1w bars are named by a day, so a close instant would read as the day after them. */
const byDate = (tf: Timeframe) => tf === '1d' || tf === '1w'

/**
 * What the chart holds up to a bar close: the instant for intraday bars, and the last bar
 * included for 1d and 1w ("Wed 16 Dec 2026", "the week of Mon 14 Dec 2026"). Always UTC.
 */
function upTo(close: number, tf: Timeframe): string {
  let at = close
  if (tf === '1d') at = Math.floor(close / DAY) * DAY - DAY
  if (tf === '1w') at = Math.floor((close - MONDAY) / WEEK) * WEEK + MONDAY - WEEK
  const day = WEEKDAY.format(new Date(at * 1000))
  const text = `${day} ${formatBarTime(at, tf, 'UTC')}`
  if (!byDate(tf)) return `${text} UTC`
  return tf === '1w' ? `the week of ${text}` : text
}

/** The slider's time: "Mon 21 Dec 2026 14:00 UTC", or "through Wed 16 Dec 2026". */
export function replayTimeText(close: number, stepTf: Timeframe): string {
  return byDate(stepTf) ? `through ${upTo(close, stepTf)}` : upTo(close, stepTf)
}

/** The legend's status in place of "Live": which bars the chart holds. */
export function replayLabel(close: number, stepTf: Timeframe): string {
  return `Replay: bars ${byDate(stepTf) ? 'through' : 'up to'} ${upTo(close, stepTf)}`
}

/** What a screen reader hears after a step or a pause. */
export function replayAnnouncement(close: number, stepTf: Timeframe): string {
  return `Replay ${byDate(stepTf) ? 'through' : 'at'} ${upTo(close, stepTf)}.`
}

/** A cell's note that its counts are older than the replay time. */
export function countsText(close: number, tf: Timeframe): string {
  return `Counts ${byDate(tf) ? 'through' : 'as of'} ${upTo(close, tf)}`
}
