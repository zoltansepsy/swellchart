import { create } from 'zustand'

/** A short status line on the chart ("Showing 1d: …"). Set by "Show on chart" and the reveal. */
export const useGapNotice = create<{ text: string | null; set: (text: string | null) => void }>(
  (set) => ({ text: null, set: (text) => set({ text }) }),
)
