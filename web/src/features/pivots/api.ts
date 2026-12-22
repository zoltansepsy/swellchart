import { useQuery } from '@tanstack/react-query'

import type { Timeframe } from '@/lib/contract'
import { fetchPivots, type Sensitivity } from '@/lib/pivots'
import { queryKeys } from '@/lib/queryKeys'

export const pivotKeys = {
  level: (instrument: string, tf: Timeframe, s: Sensitivity) =>
    [...queryKeys.pivots, instrument, tf, s] as const,
}

/** The latest 1,000 pivots at one sensitivity; off (null) fetches nothing. */
export function usePivots(instrument: string | null, tf: Timeframe, s: Sensitivity | null) {
  return useQuery({
    queryKey: pivotKeys.level(instrument ?? '', tf, s ?? 'medium'),
    queryFn: () => fetchPivots({ instrument: instrument!, tf, sensitivity: s!, limit: 1000 }),
    enabled: instrument !== null && s !== null,
    staleTime: 60_000,
    // A safety net: useRefetchOnNewBar is the main trigger.
    refetchInterval: 10 * 60_000,
  })
}
