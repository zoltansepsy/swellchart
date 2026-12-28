import { useMemo } from 'react'
import { useStore } from 'zustand'

import { TF_SECONDS } from '@/features/chart/candles'
import type { Snapshot } from '@/features/chart/chartStore'
import { useChart } from '@/features/chart/overlays/hooks'
import type { LastClose } from '@/features/scenarios/plain'
import type { Timeframe } from '@/lib/contract'

/** The last closed candle of the chart's own data, so that in replay it is the replay's. */
export function closedClose(latest: Snapshot | null, tf: Timeframe, now: number): LastClose | null {
  if (!latest) return null
  const { bar, prevClose } = latest
  const closedAt = (bar.time + TF_SECONDS[tf]) * 1000
  if (closedAt <= now && !bar.spike) return { price: bar.close, closedAt }
  // Still running (or a spike, which the engine never reads): the one before closed as it opened.
  return prevClose === null ? null : { price: prevClose, closedAt: bar.time * 1000 }
}

export function useClosedClose(): LastClose | null {
  const { store, timeframe } = useChart()
  // A string, so that a tick of the running candle redraws nothing.
  const key = useStore(store, (s) => {
    const last = closedClose(s.latest, timeframe, Date.now())
    return last ? `${last.price}|${last.closedAt}` : ''
  })
  return useMemo(() => {
    const [price, closedAt] = key.split('|').map(Number)
    return key ? { price: price!, closedAt: closedAt! } : null
  }, [key])
}
