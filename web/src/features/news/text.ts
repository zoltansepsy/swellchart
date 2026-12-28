/** The words of the news list. News is context, never a signal: nothing here rates a headline. */
import { formatClock } from '@/lib/format'
import type { Headline, NewsSource, NewsSourceError, NewsSourceState, NewsTopic } from '@/lib/news'

export const TOPIC_LABELS: Record<NewsTopic, string> = {
  hack_outage: 'Hacks and outages',
  etf: 'ETFs',
  regulation: 'Regulation',
  macro: 'US macro',
  exchange: 'Exchanges',
  other: 'Other',
}

export const SOURCE_NAMES: Record<NewsSource, string> = {
  coindesk: 'CoinDesk',
  defiant: 'The Defiant',
  fed: 'Federal Reserve',
  bea: 'BEA',
  sec: 'SEC',
  cftc: 'CFTC',
  coinbase_status: 'Coinbase status',
}

const REASONS: Record<NewsSourceError, string> = {
  refused: 'it refuses this server',
  unreachable: 'it does not answer',
  changed: 'its feed has changed',
}

/** The link if it is a web address, else null: then the title is shown as plain text. */
export function externalHref(link: string | null): string | null {
  if (link === null) return null
  try {
    const url = new URL(link)
    return url.protocol === 'https:' || url.protocol === 'http:' ? url.href : null
  } catch {
    return null
  }
}

/** What is wrong with a source, in words; null when nothing is. */
export function sourceNote(source: NewsSourceState, now: Date): string | null {
  const { name, trouble, error, read_at, newest_at } = source
  const why = error && REASONS[error] ? ` (${REASONS[error]})` : ''
  switch (trouble) {
    case null:
      return null
    case 'never_read':
      return why ? `${name}: could not be read yet${why}.` : `${name}: not read yet.`
    case 'not_reading':
      if (!read_at) return `${name}: not being read${why}.`
      // The server's clock was ahead: the date of the last read says nothing.
      if (new Date(read_at) > now)
        return `${name}: not being read${why}; its last read is dated in the future.`
      return `${name}: not read since ${formatClock(read_at, now)}${why}.`
    case 'silent':
      return newest_at
        ? `${name}: nothing new since ${formatClock(newest_at, now)}.`
        : `${name}: read, but it has given no headline.`
    default:
      return `${name}: in trouble${why}.`
  }
}

/**
 * The time an entry is listed at, and what that time is. One that was not received live is never
 * "Received": it may be far older than its arrival.
 */
export function listedAs(h: Headline): 'Received' | 'Published' | 'First read' {
  if (h.live) return 'Received'
  // Listed at its published time where the feed gave an earlier one, else at its arrival.
  return Date.parse(h.listed_at) < Date.parse(h.received_at) ? 'Published' : 'First read'
}

/** The clock time, with the date when it is not the day of `day`, and its year when that differs. */
export function timeNear(iso: string, day: string): string {
  const date = new Date(iso)
  const near = new Date(day)
  if (date.getFullYear() === near.getFullYear()) return formatClock(iso, near)
  const dated = new Intl.DateTimeFormat('en-GB', {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
  }).format(date)
  return `${dated} ${formatClock(iso, date)}`
}

/** "Today", else "Fri 18 Dec" (the year too, when it is another). */
export function dayHeading(iso: string, now: Date): string {
  const date = new Date(iso)
  if (date.toDateString() === now.toDateString()) return 'Today'
  return new Intl.DateTimeFormat('en-GB', {
    weekday: 'short',
    day: 'numeric',
    month: 'short',
    year: date.getFullYear() === now.getFullYear() ? undefined : 'numeric',
  })
    .format(date)
    .replace(',', '')
}
