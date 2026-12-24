import { create } from 'zustand'

import type { Match } from '@/lib/matches'

interface MatchReview {
  /** The match as it was when the member opened it; null: the dialog is closed. */
  match: Match | null
  open(match: Match): void
  close(): void
}

export const useMatchReview = create<MatchReview>()((set) => ({
  match: null,
  open: (match) => set({ match }),
  close: () => set({ match: null }),
}))
