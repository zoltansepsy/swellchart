/**
 * News for tests and stories, around the fixed clock 2026-12-21T15:00Z. Every headline and summary
 * is invented: none is a real one.
 */
import type { QueryClient } from '@tanstack/react-query'

import { newsKey, newsMarksKey } from '@/features/news/api'
import { PANEL_LIMIT } from '@/features/news/NewsPanel'
import { SCREEN_LIMIT } from '@/features/news/NewsScreen'
import { SOURCE_NAMES } from '@/features/news/text'
import { ApiError } from '@/lib/api'
import type {
  Headline,
  MarksTimeframe,
  NewsFilter,
  NewsMark,
  NewsMarks,
  NewsPage,
  NewsSource,
  NewsSourceState,
} from '@/lib/news'
import { movesKey } from '@/features/news/moves/api'
import { seedMoves } from '@/test/moveFixtures'

export const AS_OF = '2026-12-21T15:00:00Z'
const ALL: NewsFilter = { topic: null, source: null }

/** A post as the fast source gives it. */
export function post(id: number, handle: string, at: string, over: Partial<Headline> = {}) {
  return headline(id, {
    source: 'tree',
    name: 'Tree News',
    kind: 'post',
    handle,
    title: `Invented post ${id}`,
    link: `https://x.com/${handle}/status/${id}`,
    received_at: `2026-12-21T${at}:00Z`,
    listed_at: `2026-12-21T${at}:00Z`,
    published_at: null,
    ...over,
  })
}

/** A busy hour: runs of posts, an official account, a hack, a notice, an article, a long post. */
export const busyHeadlines: Headline[] = [
  post(30, 'examplewire', '14:56', {
    title: 'EXAMPLE EXCHANGE SAYS DEPOSITS OF ONE TOKEN ARE PAUSED FOR AN UPGRADE',
    topic: 'exchange',
  }),
  post(29, 'sample_desk', '14:51', { title: 'Invented: flows into the example fund rose' }),
  post(28, 'example_reporter', '14:47', { title: 'Invented: a hearing moves to next week' }),
  post(27, 'examplewire', '14:40', { title: 'Invented: the rate path depends on the data' }),
  post(26, 'demo_agency', '14:22', {
    title: 'Invented: the Demo Agency opens a comment period on rules for holding digital assets',
    topic: 'regulation',
    official: true,
  }),
  headline(25, {
    title: 'Example Chain fund draws fresh money, issuer says',
    received_at: '2026-12-21T14:05:00Z',
    listed_at: '2026-12-21T14:05:00Z',
    topic: 'etf',
  }),
  post(24, 'an_exceedingly_long_example_handle', '14:03', {
    title: `Invented: example bridge drained, see ${'Unbroken'.repeat(20)}`,
    topic: 'hack_outage',
  }),
  post(23, 'example_reporter', '13:59', {
    title: `Invented long post. ${'The team of the example bridge says more will follow. '.repeat(5)}`,
    topic: 'hack_outage',
  }),
  headline(22, {
    source: 'tree',
    name: 'Example Exchange',
    kind: 'notice',
    title: 'Example Exchange will lower the highest leverage on two contracts',
    received_at: '2026-12-21T13:45:00Z',
    listed_at: '2026-12-21T13:45:00Z',
    topic: 'exchange',
  }),
  headline(21, {
    source: 'tree',
    name: 'example.com',
    kind: 'article',
    title: 'What the invented jobs figures mean for the next rate meeting',
    received_at: '2026-12-21T13:30:00Z',
    listed_at: '2026-12-21T13:30:00Z',
    topic: 'macro',
  }),
]

export function headline(id: number, over: Partial<Headline> = {}): Headline {
  const source = (over.source ?? 'coindesk') as NewsSource
  const at = over.received_at ?? '2026-12-21T14:05:00Z'
  return {
    id,
    source,
    name: SOURCE_NAMES[source],
    title: `Invented headline ${id}`,
    summary: null,
    link: `https://example.com/invented/${id}`,
    published_at: at,
    about: ['crypto'],
    topic: 'other',
    received_at: at,
    listed_at: at,
    live: true,
    edited_at: null,
    versions: 1,
    kind: 'article',
    handle: null,
    official: false,
    ...over,
  }
}

export const newsHeadlines = {
  live: headline(6, {
    title: 'Example Chain fund draws fresh money, issuer says',
    summary: 'Invented example: an issuer reports more money in its Bitcoin fund.',
    topic: 'etf',
  }),
  edited: headline(5, {
    source: 'defiant',
    title: 'Example Bridge says the drained funds were larger than first reported',
    summary: 'Invented example: a bridge raises its estimate of a loss.',
    topic: 'hack_outage',
    received_at: '2026-12-21T12:10:00Z',
    listed_at: '2026-12-21T12:10:00Z',
    published_at: '2026-12-21T12:04:00Z',
    edited_at: '2026-12-21T14:40:00Z',
    versions: 3,
  }),
  notLive: headline(4, {
    source: 'fed',
    title: 'Example Board issues an invented statement on rates',
    topic: 'macro',
    about: ['us_macro'],
    live: false,
    published_at: '2026-12-21T07:00:00Z',
    listed_at: '2026-12-21T07:00:00Z',
    received_at: '2026-12-21T09:30:00Z',
  }),
  noTime: headline(3, {
    source: 'coinbase_status',
    title: 'Delayed withdrawals on an example network',
    topic: 'hack_outage',
    live: false,
    published_at: null,
    listed_at: '2026-12-21T06:15:00Z',
    received_at: '2026-12-21T06:15:00Z',
  }),
  older: headline(2, {
    source: 'sec',
    title: 'Example Commission proposes an invented custody rule',
    topic: 'regulation',
    received_at: '2026-12-18T16:20:00Z',
    listed_at: '2026-12-18T16:20:00Z',
    published_at: '2026-12-18T16:15:00Z',
  }),
}

export function source(key: NewsSource, over: Partial<NewsSourceState> = {}): NewsSourceState {
  return {
    source: key,
    name: SOURCE_NAMES[key],
    trouble: null,
    error: null,
    read_at: '2026-12-21T14:58:00Z',
    newest_at: '2026-12-21T14:05:00Z',
    ...over,
  }
}

export const quietSources = (Object.keys(SOURCE_NAMES) as NewsSource[]).map((key) => source(key))

export const troubledSources: NewsSourceState[] = [
  source('coindesk', { trouble: 'silent', newest_at: '2026-12-18T09:12:00Z' }),
  source('defiant'),
  source('sec', { trouble: 'never_read', error: 'refused', read_at: null, newest_at: null }),
  source('bea', { trouble: 'not_reading', error: 'unreachable', read_at: '2026-12-21T11:05:00Z' }),
]

export function newsPage(over: Partial<NewsPage> = {}): NewsPage {
  return {
    as_of: AS_OF,
    headlines: Object.values(newsHeadlines),
    sources: quietSources,
    next: null,
    continues_with_post: false,
    fast_news: { state: 'never_connected', since: null },
    ...over,
  }
}

export function seedNews(
  client: QueryClient,
  page: NewsPage = newsPage(),
  { filter = ALL, limit = SCREEN_LIMIT }: { filter?: NewsFilter; limit?: number } = {},
) {
  client.setQueryData(newsKey(filter, limit), { pages: [page], pageParams: [undefined] })
  // The News screen's number on the tab: no sudden move, unless seeded already.
  if (!client.getQueryData(movesKey)) seedMoves(client)
}

export function seedPanelNews(client: QueryClient, page?: NewsPage) {
  seedNews(client, page, { limit: PANEL_LIMIT })
}

export function seedNewsLoading(client: QueryClient, limit = SCREEN_LIMIT) {
  void client.prefetchInfiniteQuery({
    queryKey: newsKey(ALL, limit),
    queryFn: () => new Promise<never>(() => {}),
    initialPageParam: undefined,
    getNextPageParam: () => undefined,
  })
}

export function seedNewsError(client: QueryClient, limit = SCREEN_LIMIT) {
  const queryKey = newsKey(ALL, limit)
  client
    .getQueryCache()
    .build(client, { queryKey })
    .setState({
      status: 'error',
      error: new ApiError(500, 'Something went wrong'),
      errorUpdateCount: 1,
      errorUpdatedAt: Date.now(),
      fetchStatus: 'idle',
    })
  client.setQueryDefaults(queryKey, { retryOnMount: false })
}

export function mark(id: number, at: string, over: Partial<NewsMark> = {}): NewsMark {
  const source = over.source ?? 'coindesk'
  return {
    id,
    source,
    name: SOURCE_NAMES[source],
    topic: 'etf',
    title: `Invented headline ${id}`,
    link: `https://example.com/invented/${id}`,
    at,
    edited_at: null,
    ...over,
  }
}

/** Marks as hours before `AS_OF`, newest first. Three arrived within half an hour. */
export function newsMarks(over: Partial<NewsMarks> = {}): NewsMarks {
  const hoursAgo = (h: number) => new Date(Date.parse(AS_OF) - h * 3_600_000).toISOString()
  return {
    as_of: AS_OF,
    since: hoursAgo(72),
    official_only: false,
    marks: [
      mark(8, hoursAgo(1.5), {
        title: 'Example Chain fund draws fresh money, issuer says',
        edited_at: hoursAgo(0.5),
      }),
      mark(7, hoursAgo(9), { source: 'fed', topic: 'macro', title: 'Example statement on rates' }),
      mark(6, hoursAgo(9.2), { source: 'defiant', topic: 'hack_outage' }),
      mark(5, hoursAgo(9.4), { source: 'sec', topic: 'regulation' }),
      mark(4, hoursAgo(30), { source: 'coinbase_status', topic: 'hack_outage' }),
      mark(3, hoursAgo(55)),
    ],
    ...over,
  }
}

export function seedNewsMarks(
  client: QueryClient,
  tf: MarksTimeframe,
  data: NewsMarks = newsMarks(),
) {
  client.setQueryData(newsMarksKey(tf), data)
}
