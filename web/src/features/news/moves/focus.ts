import { create } from 'zustand'

import type { PriceMove } from '@/lib/moves'

/** The move "Show on chart" asked for, until the chart has gone to it. */
export const useMoveFocus = create<{
  move: PriceMove | null
  set: (move: PriceMove | null) => void
}>((set) => ({ move: null, set: (move) => set({ move }) }))
