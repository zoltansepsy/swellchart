/** The words of the news list. News is context, never a signal: nothing here rates a headline. */
import { formatClock } from '@/lib/format'
import type {
  Headline,
  NewsFilter,
  NewsPage,
  NewsPosts,
  NewsSource,
  NewsSourceError,
  NewsSourceState,
  NewsTopic,
} from '@/lib/news'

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

export const FILTER_SOURCES: Record<NewsSource | 'tree', string> = {
  ...SOURCE_NAMES,
  tree: 'Fast news (Tree News)',
}

export const POSTS_LABELS: Record<NewsPosts, string> = {
  all: 'All',
  without: 'Without posts',
  only: 'Posts only',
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

/** Who says it: a post's account, or what kind of thing the fast source passed on. */
export function saidBy(h: Headline): string {
  // The feeds are named as they are; so is what the fast source calls "…, via Tree News".
  if (h.source !== 'tree' || h.name.endsWith(', via Tree News')) return h.name
  const site = h.name === 'Tree News' ? null : h.name
  switch (h.kind) {
    case 'post':
      return h.handle ? `Post by @${h.handle}` : 'Post'
    case 'notice':
      return site ? `Notice from ${site}` : 'Notice'
    case 'article':
      return site ? `Article on ${site}` : 'Article'
    case 'government':
      return site ? `Government page · ${site}` : 'Government page'
    default:
      return h.name
  }
}

/** The words of the link to the source. */
export function openWords(href: string): string {
  const host = new URL(href).hostname.replace(/^www\./, '')
  if (host === 'x.com') return 'Open on X'
  return host === 'truthsocial.com' ? 'Open on Truth Social' : 'Open'
}

/** The fast source in words; null when there is nothing to say. */
export function fastNewsNote(
  fast: NewsPage['fast_news'],
  now: Date,
): { text: string; broken: boolean } | null {
  if (!fast) return null
  const since = fast.since ? ` since ${formatClock(fast.since, now)}` : ''
  const broken = (words: string) => ({
    text: `${words} Headlines may be missing.`,
    broken: true,
  })
  switch (fast.state) {
    case 'connected':
      return { text: 'connected. Posts arrive within seconds.', broken: false }
    case 'lost':
      return broken(`connection lost${since}.`)
    case 'silent':
      return broken(`connected, but nothing has arrived${since}.`)
    case 'not_allowed':
      return broken('not allowed: the source refuses the app.')
    // Not in use, or never connected: nothing to say in the list.
    default:
      return null
  }
}

/** Why a list of the fast source alone can have nothing to do with a quiet day. */
export function noFastNews(fast: NewsPage['fast_news']): string | null {
  if (fast?.state === 'not_in_use')
    return 'Fast news is not in use, so its headlines are not collected.'
  return fast?.state === 'never_connected' ? 'Fast news has not been connected yet.' : null
}

/** The filters that are on, in words. */
export function filtersOn({ topic, source, posts = 'all' }: NewsFilter): string[] {
  return [
    topic && TOPIC_LABELS[topic],
    source && FILTER_SOURCES[source],
    posts !== 'all' && POSTS_LABELS[posts],
  ].filter((w): w is string => Boolean(w))
}

const LONG = 200
const START = 160

/** The start of a long text, to the last whole word; null for one that needs no cutting. */
export function shortened(text: string): string | null {
  if (text.length <= LONG) return null
  const start = text.slice(0, START)
  const space = start.lastIndexOf(' ')
  // By characters where there is no space near the end: an address, a row of one letter.
  const words = space > START / 2 ? start.slice(0, space) : start.replace(/[\ud800-\udbff]$/, '')
  return `${words}…`
}
