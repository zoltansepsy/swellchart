import { useQuery } from '@tanstack/react-query'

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
 * The releases and the server's time now: the `as_of` of its last answer and the time passed since
 * it came, renewed every half minute. A wrong device clock does no harm.
 */
export function useReleaseNow() {
  const query = useReleases()
  const clock = useNow(MINUTE / 2)
  const { data, dataUpdatedAt } = query
  const now = data ? Date.parse(data.as_of) + Math.max(0, clock - dataUpdatedAt) : clock
  return { ...query, now }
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
