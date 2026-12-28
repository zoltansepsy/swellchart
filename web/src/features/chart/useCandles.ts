import { useInfiniteQuery, useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useMemo } from 'react'

import {
  FIRST_PAGE,
  MAX_LOADED_BARS,
  OLDER_PAGE,
  RECENT_LIMIT,
  fetchCandleChunk,
  mergePages,
  type Bar,
  type CandleChunk,
  type ChunkRange,
} from '@/features/chart/candles'
import type { Timeframe } from '@/lib/contract'
import { queryKeys } from '@/lib/queryKeys'

const EMPTY: readonly Bar[] = []

export interface CandlesState {
  /** Dataset identity: `${instrument}|${tf}`. */
  key: string
  status: 'pending' | 'error' | 'success'
  error: unknown
  /** Oldest first; the same array until the pages change. */
  history: readonly Bar[]
  recent: readonly Bar[]
  hasOlder: boolean
  loadingOlder: boolean
  olderError: unknown
  /** When `olderError` happened, in ms. */
  olderErrorAt?: number
  loadOlder: () => void
  retry: () => void
  refreshRecent: () => void
}

/**
 * Candles for the chart: the history (latest 1,000 bars, then 5,000 older bars per page, at most
 * 50,000) and a small "recent" query that keeps the end current. Both are polled or refetched
 * separately so a tick never reloads the history.
 */
export function useCandles(
  instrument: string | null,
  tf: Timeframe,
  { live }: { live: boolean },
): CandlesState {
  const queryClient = useQueryClient()
  const base = [...queryKeys.candles, instrument, tf] as const
  const historyKey = [...base, 'history']

  const history = useInfiniteQuery({
    queryKey: historyKey,
    queryFn: ({ pageParam, signal }) => fetchCandleChunk(instrument!, tf, pageParam, signal),
    initialPageParam: { end: null, limit: FIRST_PAGE } as ChunkRange,
    // "Next" means older: the page before the oldest bar loaded.
    getNextPageParam: (last: CandleChunk, all: CandleChunk[]) => {
      const total = all.reduce((n, page) => n + page.bars.length, 0)
      // The last page is cut so the total is exactly MAX_LOADED_BARS.
      const limit = Math.min(OLDER_PAGE, MAX_LOADED_BARS - total)
      return last.hasMore && last.oldestTs && limit > 0
        ? ({ end: last.oldestTs, limit } satisfies ChunkRange)
        : undefined
    },
    enabled: instrument !== null,
    staleTime: Infinity,
    gcTime: 10 * 60_000,
    // A Realtime rejoin would refetch every page (features/live/realtime.ts); the recent query
    // covers what changed.
    meta: { refetchOnRealtimeReconnect: false },
  })

  const recent = useQuery({
    queryKey: [...base, 'recent'],
    queryFn: ({ signal }) => fetchCandleChunk(instrument!, tf, { limit: RECENT_LIMIT }, signal),
    enabled: history.isSuccess,
    staleTime: 30_000,
    // With a stream the poll only backstops the stored bars; without one it is the live price.
    refetchInterval: live ? 5 * 60_000 : 60_000,
  })

  const bars = useMemo(
    () => (history.data ? mergePages(history.data.pages) : EMPTY),
    [history.data],
  )
  const recentBars = recent.data?.bars ?? EMPTY

  // More than a page of bars arrived since the first page: reload the history from its first page
  // rather than leave a hole.
  const newestHistory = bars[bars.length - 1]?.time
  const oldestRecent = recentBars[0]?.time
  const hole =
    recent.data?.hasMore === true &&
    newestHistory !== undefined &&
    oldestRecent !== undefined &&
    oldestRecent > newestHistory
  useEffect(() => {
    if (hole) void queryClient.resetQueries({ queryKey: historyKey, exact: true })
    // eslint-disable-next-line react-hooks/exhaustive-deps -- historyKey is derived from the inputs below
  }, [hole, queryClient, instrument, tf])

  const { hasNextPage, isFetchingNextPage, fetchNextPage, isFetchNextPageError, refetch } = history
  const loadOlder = useCallback(() => {
    if (hasNextPage && !isFetchingNextPage) void fetchNextPage({ cancelRefetch: false })
  }, [hasNextPage, isFetchingNextPage, fetchNextPage])
  const retry = useCallback(() => {
    if (isFetchNextPageError) void fetchNextPage({ cancelRefetch: false })
    else void refetch()
  }, [isFetchNextPageError, fetchNextPage, refetch])
  const refetchRecent = recent.refetch
  const refreshRecent = useCallback(() => void refetchRecent(), [refetchRecent])

  return {
    key: `${instrument}|${tf}`,
    status: history.isError && !history.data ? 'error' : history.data ? 'success' : 'pending',
    error: history.error,
    history: bars,
    recent: recentBars,
    hasOlder: hasNextPage,
    loadingOlder: isFetchingNextPage,
    olderError: isFetchNextPageError ? history.error : null,
    olderErrorAt: history.errorUpdatedAt,
    loadOlder,
    retry,
    refreshRecent,
  }
}
