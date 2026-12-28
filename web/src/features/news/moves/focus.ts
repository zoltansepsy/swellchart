import { useEffect, useRef } from 'react'
import { create } from 'zustand'

import type { Timeframe } from '@/lib/contract'
import type { PriceMove } from '@/lib/moves'

/** The move "Show on chart" asked for, until the chart has gone to it. */
export const useMoveFocus = create<{
  move: PriceMove | null
  set: (move: PriceMove | null) => void
}>((set) => ({ move: null, set: (move) => set({ move }) }))

/**
 * Ends an unfinished "Show on chart" once the chart it was for is no longer there to go to it, so
 * that it cannot move the chart later. `gone`: the single live chart or its marks are not shown,
 * or its candles failed to load.
 */
export function useMoveFocusEnds(instrument: string | null, timeframe: Timeframe, gone: boolean) {
  const move = useMoveFocus((s) => s.move)
  const lost = move !== null && (gone || move.instrument !== instrument || timeframe !== '15m')
  useEffect(() => {
    if (lost) useMoveFocus.getState().set(null)
  }, [lost])
  // Leaving the page. A task later, as StrictMode runs an effect's cleanup and then the effect again.
  const mounted = useRef(false)
  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
      queueMicrotask(() => {
        if (!mounted.current) useMoveFocus.getState().set(null)
      })
    }
  }, [])
}
