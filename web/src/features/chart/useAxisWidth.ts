import { useSyncExternalStore } from 'react'

import { useChart } from '@/features/chart/overlays/hooks'

/**
 * The price axis as wide as it really is (tags such as "Inv 92,506.51" widen it), kept current on
 * every render: what lies over the chart never reaches under it.
 */
export function useAxisWidth(): number {
  const { chart } = useChart()
  return useSyncExternalStore(
    (notify) => {
      // The time scale resizes whenever the axis does (a tag widens it, the window changes).
      // The library fires this before it stores the new axis width: read it after the layout.
      const later = () => queueMicrotask(notify)
      chart.timeScale().subscribeSizeChange(later)
      return () => chart.timeScale().unsubscribeSizeChange(later)
    },
    () => chart.priceScale('right').width(),
  )
}
