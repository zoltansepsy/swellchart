import { useInfiniteQuery, useQuery } from '@tanstack/react-query'

import { fetchNews, fetchNewsMarks, type MarksTimeframe, type NewsFilter } from '@/lib/news'
import { queryKeys } from '@/lib/queryKeys'

export const newsKey = ({ topic, source, posts = 'all' }: NewsFilter, limit: number) =>
  [...queryKeys.news, topic, source, posts, limit] as const

/** Stored headlines, newest first. No live event announces news: asked again every minute. */
export function useNews(filter: NewsFilter, limit: number) {
  return useInfiniteQuery({
    queryKey: newsKey(filter, limit),
    queryFn: ({ pageParam, signal }) => fetchNews(filter, { limit, before: pageParam }, signal),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (page) => page.next ?? undefined,
    staleTime: 30_000,
    // Every loaded page is asked again: further apart, so that it stays about a request a minute.
    refetchInterval: (query) => 60_000 * Math.max(1, query.state.data?.pages.length ?? 1),
    // A tab or phone app that comes back must not show yesterday's list under "Today".
    refetchOnWindowFocus: true,
  })
}

export const newsMarksKey = (tf: MarksTimeframe) => [...queryKeys.news, 'marks', tf] as const

/** The chart's news marks, asked again every minute as the list is. */
export function useNewsMarks(tf: MarksTimeframe) {
  return useQuery({
    queryKey: newsMarksKey(tf),
    queryFn: ({ signal }) => fetchNewsMarks(tf, signal),
    staleTime: 30_000,
    refetchInterval: 60_000,
    refetchOnWindowFocus: true,
  })
}
