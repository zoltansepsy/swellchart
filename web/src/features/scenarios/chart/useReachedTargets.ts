import { useMemo } from 'react'
import { useStore } from 'zustand'

import { useChart } from '@/features/chart/overlays/hooks'
import { targetReached } from '@/features/scenarios/plain'
import type { Scenario } from '@/lib/contract'

const NONE: ReadonlySet<number> = new Set()

/** The count's targets that price has been at, by place from 0. */
export function useReachedTargets(s: Scenario | null): ReadonlySet<number> {
  const { controller, store } = useChart()
  // A string, so that a tick which reaches nothing new redraws nothing.
  const key = useStore(store, (state) => {
    const bar = state.latest?.bar
    if (!s || !bar) return ''
    const last = { price: bar.close, closedAt: Date.now() }
    return s.targets
      .flatMap((t, i) =>
        targetReached(s, t.zone, last, (time, side) => controller.extremeSince(time, side))
          ? [i]
          : [],
      )
      .join()
  })
  return useMemo(() => (key ? new Set(key.split(',').map(Number)) : NONE), [key])
}
