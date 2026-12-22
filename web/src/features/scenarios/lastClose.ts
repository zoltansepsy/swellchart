import { useQuery } from '@tanstack/react-query'

import { RECENT_LIMIT, fetchCandleChunk } from '@/features/chart/candles'
import type { Timeframe } from '@/lib/contract'
import { queryKeys } from '@/lib/queryKeys'

/**
 * The last close of an instrument and timeframe. It shares the chart's "recent" query (same key and
 * function, features/chart/useCandles.ts), so on the chart screen it costs no request.
 * Lazy-only: it imports the chart's candle module, which stays out of the main bundle.
 */
export function useLastClose(instrument: string | null, tf: Timeframe): number | null {
  const { data } = useQuery({
    queryKey: [...queryKeys.candles, instrument, tf, 'recent'],
    queryFn: ({ signal }) => fetchCandleChunk(instrument!, tf, { limit: RECENT_LIMIT }, signal),
    enabled: instrument !== null,
    staleTime: 30_000,
    select: (d) => d.bars.at(-1)?.close ?? null,
  })
  return data ?? null
}
