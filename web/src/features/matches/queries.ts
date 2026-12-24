/**
 * The trades that can be matched with plans. The app shell imports this file, so it imports nothing
 * from a directory the bundle test forbids.
 */
import { useQuery } from '@tanstack/react-query'

import { useAccountConnected } from '@/features/account/queries'
import { fetchMatches, type Match, type Matches } from '@/lib/matches'
import { queryKeys } from '@/lib/queryKeys'

export const matchKeys = { list: [...queryKeys.matches, 'list'] } as const

export interface MatchesResult {
  /** undefined while it is not known, and without a connected account. */
  data: Matches | undefined
  /** The last request failed (there may still be older data). */
  isError: boolean
  retry: () => void
}

/** `watch`: a surface that lists them is open, so ask again every minute. */
export function useMatches({ watch = false } = {}): MatchesResult {
  const connected = useAccountConnected()
  const query = useQuery({
    queryKey: matchKeys.list,
    queryFn: ({ signal }) => fetchMatches(signal),
    enabled: connected,
    staleTime: 30_000,
    refetchOnWindowFocus: true,
    refetchInterval: watch ? 60_000 : false,
  })
  return {
    data: connected ? query.data : undefined,
    isError: connected && query.isError,
    retry: () => void query.refetch(),
  }
}

export const needsAnswer = (m: Match) => m.state === 'proposed' || m.state === 'update'
