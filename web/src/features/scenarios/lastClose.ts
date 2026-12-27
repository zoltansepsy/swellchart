import { useQuery } from '@tanstack/react-query'

import { RECENT_LIMIT, TF_SECONDS, fetchCandleChunk, type Bar } from '@/features/chart/candles'
import type { LastClose } from '@/features/scenarios/plain'
import type { Timeframe } from '@/lib/contract'
import { queryKeys } from '@/lib/queryKeys'

/** The newest candle the engine would count: it never reads one flagged as a spike. */
export function lastCloseOf(bars: readonly Bar[], tf: Timeframe): LastClose | null {
  const bar = bars.findLast((b) => !b.spike)
  return bar ? { price: bar.close, closedAt: (bar.time + TF_SECONDS[tf]) * 1000 } : null
}

/**
 * The last close of an instrument and timeframe, polled so that counts are not compared with an
 * old one (a wave count event refreshes it too, features/live/invalidate.ts). It shares the
 * chart's "recent" query (same key and function, features/chart/useCandles.ts).
 * Lazy-only: it imports the chart's candle module, which stays out of the main bundle.
 */
export function useLastClose(instrument: string | null, tf: Timeframe): LastClose | null {
  const { data } = useQuery({
    queryKey: [...queryKeys.candles, instrument, tf, 'recent'],
    queryFn: ({ signal }) => fetchCandleChunk(instrument!, tf, { limit: RECENT_LIMIT }, signal),
    enabled: instrument !== null,
    staleTime: 30_000,
    refetchInterval: 60_000,
    select: (d) => lastCloseOf(d.bars, tf),
  })
  return data ?? null
}
