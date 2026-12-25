import { useInfiniteQuery } from '@tanstack/react-query'

import { fetchNews, type NewsFilter } from '@/lib/news'
import { queryKeys } from '@/lib/queryKeys'

export const newsKey = ({ topic, source }: NewsFilter, limit: number) =>
  [...queryKeys.news, topic, source, limit] as const

/** Stored headlines, newest first. No live event announces news: asked again every minute. */
export function useNews(filter: NewsFilter, limit: number) {
  return useInfiniteQuery({
    queryKey: newsKey(filter, limit),
    queryFn: ({ pageParam, signal }) => fetchNews(filter, { limit, before: pageParam }, signal),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (page) => page.next ?? undefined,
    staleTime: 30_000,
    refetchInterval: 60_000,
  })
}
