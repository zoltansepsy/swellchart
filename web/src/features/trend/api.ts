import { useQuery } from '@tanstack/react-query'

import { queryKeys } from '@/lib/queryKeys'
import { fetchTrendFilter, fetchTrendHistory } from '@/lib/trendFilter'

/** The filter's current state. Events refresh it when the limit changes; the score and the
 * volatility change daily without one, so it is also read every five minutes. */
export function useTrendFilter() {
  return useQuery({
    queryKey: [...queryKeys.trendFilter, 'state'],
    queryFn: ({ signal }) => fetchTrendFilter(signal),
    staleTime: 60_000,
    refetchInterval: 300_000,
  })
}

/** The past days as computed now. Refreshed like the state: a new day need not send an event. */
export function useTrendHistory() {
  return useQuery({
    queryKey: [...queryKeys.trendFilter, 'history'],
    queryFn: ({ signal }) => fetchTrendHistory(signal),
    staleTime: 300_000,
    refetchInterval: 300_000,
  })
}
