import { useQueryClient, type QueryKey } from '@tanstack/react-query'
import { useEffect, useRef } from 'react'

import { useChart } from '@/features/chart/overlays/hooks'

/** The worker's steps run after a bar closes, so the new FVGs and pivots are ready about now. */
export const REFETCH_DELAY_MS = 45_000

/**
 * FVGs and pivots have no live events. Refetches them a while after the chart's newest bar
 * changes (one pending timer; cleared on unmount). The first bar seen does not count.
 */
export function useRefetchOnNewBar(keys: readonly QueryKey[]) {
  const { store } = useChart()
  const client = useQueryClient()
  const latest = useRef(keys)
  useEffect(() => {
    latest.current = keys
  })
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout> | undefined
    let last = store.getState().latest?.bar.time
    const unsubscribe = store.subscribe((state) => {
      const time = state.latest?.bar.time
      if (time === undefined) return
      const previous = last
      last = time
      if (previous === undefined || time <= previous) return
      clearTimeout(timer)
      timer = setTimeout(() => {
        for (const queryKey of latest.current) void client.invalidateQueries({ queryKey })
      }, REFETCH_DELAY_MS)
    })
    return () => {
      unsubscribe()
      clearTimeout(timer)
    }
  }, [store, client])
}
