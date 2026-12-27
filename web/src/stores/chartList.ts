import { create } from 'zustand'

/** Asks the chart on screen for its list "What is on the chart now" (the Layers menu). */
export const useChartList = create<{ asked: number; ask: () => void }>((set) => ({
  asked: 0,
  ask: () => set((s) => ({ asked: s.asked + 1 })),
}))
