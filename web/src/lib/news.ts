/**
 * News headlines (GET /news). Mirrors backend/src/swellchart/api/news.py; change both together.
 * Times are ISO strings. Titles, summaries and names are plain text. Context, not a signal.
 */
import { api } from '@/lib/api'

export type NewsSource = 'coindesk' | 'defiant' | 'fed' | 'bea' | 'sec' | 'cftc' | 'coinbase_status'
export type NewsTopic = 'hack_outage' | 'etf' | 'regulation' | 'macro' | 'exchange' | 'other'
export type NewsAbout = 'bitcoin' | 'ether' | 'crypto' | 'us_macro'
export type NewsTrouble = 'never_read' | 'not_reading' | 'silent'
/** What an item is: a feed's by its source, a Tree News item its own. */
export type NewsKind = 'post' | 'article' | 'notice' | 'government'
export type FastNewsState =
  'connected' | 'lost' | 'silent' | 'not_allowed' | 'not_in_use' | 'never_connected'
export type NewsSourceError = 'refused' | 'unreachable' | 'changed'

/**
 * One item of one source. Title, summary, link and labels are its latest version's; the published,
 * received and listed times and `live` are its first version's.
 */
export interface Headline {
  id: number
  /** `tree` (Tree News) only when asked for: `all_sources` or `source=tree`. */
  source: NewsSource | 'tree'
  name: string
  title: string
  summary: string | null
  /** Null: only for a `tree` item without a safe address. */
  link: string | null
  published_at: string | null
  about: NewsAbout[]
  topic: NewsTopic
  /** When the first version arrived. */
  received_at: string
  /** Its place in the list. */
  listed_at: string
  /** The first version arrived as it came out. */
  live: boolean
  /** When the latest version arrived; null: never edited. */
  edited_at: string | null
  versions: number
  /** This, `handle` and `official`: absent from an older server. */
  kind?: NewsKind
  /** Of a post: the account. */
  handle?: string | null
  /** That account is an official body's. */
  official?: boolean
}

export interface NewsSourceState {
  source: NewsSource
  name: string
  trouble: NewsTrouble | null
  error: NewsSourceError | null
  read_at: string | null
  newest_at: string | null
}

export interface NewsPage {
  as_of: string
  headlines: Headline[]
  sources: NewsSourceState[]
  next: string | null
  /** The first headline after this page is a post: a run of posts at its end may go on. */
  continues_with_post?: boolean
  /** The fast source (Tree News), and since when; `since` null: it says no time. */
  fast_news?: { state: FastNewsState; since: string | null }
}

/** Only the fast source has posts. The server applies it, so that paging stays right. */
export type NewsPosts = 'all' | 'without' | 'only'

export interface NewsFilter {
  /** Null: all. */
  topic: NewsTopic | null
  source: NewsSource | 'tree' | null
  /** Absent: all. */
  posts?: NewsPosts
}

export function fetchNews(
  { topic, source, posts = 'all' }: NewsFilter,
  { limit, before }: { limit: number; before?: string },
  signal?: AbortSignal,
): Promise<NewsPage> {
  const params = new URLSearchParams()
  if (topic) params.set('topic', topic)
  if (source) params.set('source', source)
  // Without a source the server gives the feeds only, unless all are asked for.
  else params.set('all_sources', 'true')
  if (posts !== 'all') params.set('posts', posts)
  params.set('limit', String(limit))
  if (before) params.set('before', before)
  return api<NewsPage>(`/news?${params}`, { signal })
}

/** The timeframes whose chart has news marks. */
export type MarksTimeframe = '15m' | '1h' | '4h' | '1d'

/** A headline that was seen as it came out, on an important topic (GET /news/marks). */
export interface NewsMark {
  id: number
  source: NewsSource
  name: string
  /** The marking version's: the first that is relevant and on an important topic. */
  topic: NewsTopic
  /** This and `link`: the latest version's. */
  title: string
  link: string
  /** When the marking version arrived. */
  at: string
  /** When the latest version arrived, if it is newer than the marking one; else null. */
  edited_at: string | null
}

export interface NewsMarks {
  as_of: string
  /** The marks are complete from here on; null: nothing is stored yet. */
  since: string | null
  /** Only official sources, as on 4h and 1d. */
  official_only: boolean
  /** Newest first. */
  marks: NewsMark[]
}

export function fetchNewsMarks(tf: MarksTimeframe, signal?: AbortSignal): Promise<NewsMarks> {
  return api<NewsMarks>(`/news/marks?tf=${tf}`, { signal })
}
