import { useQuery } from '@tanstack/react-query'

import { agedContext } from '@/features/context/readings'
import { useNow } from '@/hooks/useNow'
import { fetchMarketContext } from '@/lib/marketContext'
import { queryKeys } from '@/lib/queryKeys'
import { fetchReleases } from '@/lib/releases'

const MINUTE = 60_000

export function useReleases() {
  return useQuery({
    queryKey: queryKeys.releases,
    queryFn: ({ signal }) => fetchReleases(signal),
    staleTime: 5 * MINUTE,
    refetchInterval: 15 * MINUTE,
  })
}

/**
 * The server's time now: the `as_of` of its last answer and the time passed since it came, renewed
 * every half minute. A wrong device clock does no harm.
 */
function useServerNow(asOf: string | undefined, updatedAt: number): number {
  const clock = useNow(MINUTE / 2)
  return asOf ? Date.parse(asOf) + Math.max(0, clock - updatedAt) : clock
}

export function useReleaseNow() {
  const query = useReleases()
  return { ...query, now: useServerNow(query.data?.as_of, query.dataUpdatedAt) }
}

/** The hourly market readings: the worker reads them once an hour. */
export function useMarketContext() {
  return useQuery({
    queryKey: queryKeys.marketContext,
    queryFn: ({ signal }) => fetchMarketContext(signal),
    staleTime: 5 * MINUTE,
    refetchInterval: 10 * MINUTE,
  })
}

/** The readings as they stand now: one that grew old since the last answer has lost its word. */
export function useMarketNow() {
  const query = useMarketContext()
  const { data } = query
  const now = useServerNow(data?.as_of, query.dataUpdatedAt)
  return { data: data && agedContext(data, now), isError: query.isError, now }
}
