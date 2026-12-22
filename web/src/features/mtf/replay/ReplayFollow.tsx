import { useEffect, useRef } from 'react'

import { useChart } from '@/features/chart/overlays/hooks'

/**
 * Keeps the replay time in view: after the chart was rebuilt (`rebased` is a new history), or when
 * the user was at the right edge, it scrolls back to the newest bar; a chart the user scrolled
 * back is left alone (Lightweight Charts follows appends itself). It reacts to the controller's
 * store, not to props: an overlay's effect runs before the chart's own `setData`.
 */
export function ReplayFollow({ rebased }: { rebased: unknown }) {
  const { chart, store } = useChart()
  // The latest value, read inside the store callback (children's effects run before the chart's).
  const latest = useRef(rebased)
  useEffect(() => {
    latest.current = rebased
  })

  useEffect(() => {
    let time = store.getState().latest?.bar.time
    let seen: unknown = null
    return store.subscribe((state) => {
      const next = state.latest?.bar.time
      if (next === time) return
      time = next
      const scale = chart.timeScale()
      const atEdge = scale.scrollPosition() > -2
      const wasRebased = latest.current !== seen
      seen = latest.current
      if (wasRebased || atEdge) scale.scrollToPosition(scale.options().rightOffset, false)
    })
  }, [chart, store])
  return null
}
