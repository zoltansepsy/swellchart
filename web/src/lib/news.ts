/**
 * News headlines (GET /news). Mirrors backend/src/swellchart/api/news.py; change both together.
 * Times are ISO strings. Titles, summaries and names are plain text. Context, not a signal.
 */
import { api } from '@/lib/api'

export type NewsSource = 'coindesk' | 'defiant' | 'fed' | 'bea' | 'sec' | 'cftc' | 'coinbase_status'
export type NewsTopic = 'hack_outage' | 'etf' | 'regulation' | 'macro' | 'exchange' | 'other'
export type NewsAbout = 'bitcoin' | 'ether' | 'crypto' | 'us_macro'
export type NewsTrouble = 'never_read' | 'not_reading' | 'silent'
export type NewsSourceError = 'refused' | 'unreachable' | 'changed'

/**
 * One item of one source. Title, summary, link and labels are its latest version's; the published,
 * received and listed times and `live` are its first version's.
 */
export interface Headline {
  id: number
  source: NewsSource
  name: string
  title: string
  summary: string | null
  link: string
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
}

export interface NewsFilter {
  /** Null: all. */
  topic: NewsTopic | null
  source: NewsSource | null
}

export function fetchNews(
  { topic, source }: NewsFilter,
  { limit, before }: { limit: number; before?: string },
  signal?: AbortSignal,
): Promise<NewsPage> {
  const params = new URLSearchParams()
  if (topic) params.set('topic', topic)
  if (source) params.set('source', source)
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
