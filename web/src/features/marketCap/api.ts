import { keepPreviousData, useQuery } from '@tanstack/react-query'

import { api } from '@/lib/api'

export type CapTimeframe = '15m' | '1h' | '4h' | '1d' | '1w'

/** GET /market-cap (backend/src/swellchart/api/market_cap.py). Samples, not traded prices. */
export interface MarketCap {
  as_of: string
  tf: CapTimeframe
  source: string
  source_name: string
  source_url: string
  state: 'ok' | 'newest_left_out' | 'waiting' | 'not_updating' | 'off' | 'unavailable'
  reason: string | null
  not_updating_since: string | null
  /** Set when the newest stored samples are faulty and left out: the last shown one's time. */
  shown_until: string | null
  collected_since: string | null
  read_at: string | null
  periods: CapPeriod[]
  has_more: boolean
}

export interface CapPeriod {
  ts: string
  total_usd: number
  btc_percent: number | null
  /** When the period's last sample is from: the value is that sample's. */
  last_ts: string
}

export const capKey = (tf: CapTimeframe) => ['market-cap', tf] as const

/** The newest periods of one length, asked again as often as the source is sampled. */
export function useMarketCap(tf: CapTimeframe) {
  return useQuery({
    queryKey: capKey(tf),
    queryFn: ({ signal }) => api<MarketCap>(`/market-cap?tf=${tf}&limit=1000`, { signal }),
    staleTime: 60_000,
    refetchInterval: 5 * 60_000,
    placeholderData: keepPreviousData,
  })
}
