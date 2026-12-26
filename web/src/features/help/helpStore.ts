/**
 * The way from a hint to the help panel. Without an opener a hint shows no "More in Help" link, so
 * the panel registers itself here.
 */
import { create } from 'zustand'

import type { TermKey } from '@/features/help/terms'

export const useHelp = create<{ opener: ((term: TermKey) => void) | null }>(() => ({
  opener: null,
}))
