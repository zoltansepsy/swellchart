import { timeNear } from '@/features/news/text'
import { decimalsForTick, formatClock, formatPrice } from '@/lib/format'
import type { Instrument } from '@/lib/market'
import type { MoveHeadline, PriceMove } from '@/lib/moves'

// The sentences of the Telegram message (backend/src/swellchart/moves/messages.py), word for word.
export const NO_HEADLINE = 'No headline found so far.'
export const NOT_CONNECTED =
  'Fast news was not connected the whole time, so headlines may be missing.'
export const NOT_IN_USE = 'The fastest news source is not in use, so headlines may be missing.'
export const NOT_THE_CAUSE = 'Close in time does not prove the cause. Context, not a signal.'
export const CONTEXT = 'Context, not a signal.'

/** As the rule of the headlines: published from this long before the move began. */
const LEAD_MS = 10 * 60_000

export const percent = (fraction: number) => `${(100 * fraction).toFixed(1)}%`

export const usualSize = (fraction: number) =>
  // What would be shown as 0.0% says nothing.
  fraction < 0.0005 ? 'less than 0.1%' : percent(fraction)

export function moveMinutes(m: PriceMove): number {
  return Math.max(1, Math.round((Date.parse(m.ended_at) - Date.parse(m.started_at)) / 60_000))
}

export const inMinutes = (n: number) => `${n} ${n === 1 ? 'minute' : 'minutes'}`

/** "Fell 1.8% in 5 minutes". */
export function moveWords(m: PriceMove): string {
  const went = m.direction === 'up' ? 'Rose' : 'Fell'
  return `${went} ${percent(m.size)} in ${inMinutes(moveMinutes(m))}`
}

export function movePrice(value: number, instrument: Instrument | undefined): string {
  return formatPrice(value, instrument ? decimalsForTick(instrument.tick_size) : 0)
}

export function headlineCount(m: PriceMove): string {
  const n = m.headlines.length + m.headlines_left_out
  if (n === 0) {
    // A break may not look like quiet news.
    if (m.tree_connected === true) return 'no headline found'
    const why = m.tree_connected === false ? 'not connected the whole time' : 'not in use'
    return `no headline found, fast news ${why}`
  }
  return `${n} ${n === 1 ? 'headline' : 'headlines'}`
}

/** From – to, the start with its date when the move went over midnight. */
export const moveSpan = (m: PriceMove) =>
  `${timeNear(m.started_at, m.ended_at)}–${formatClock(m.ended_at, new Date(m.ended_at))}`

/** The source's own time, unless it says only a day or an old one; dated on another day. */
export function headlineTime(h: MoveHeadline, m: PriceMove): string {
  const published = h.published_at
  const own = published !== null && Date.parse(published) >= Date.parse(m.started_at) - LEAD_MS
  return timeNear(own ? published : h.listed_at, m.ended_at)
}
