import { create } from 'zustand'
import { persist } from 'zustand/middleware'

import type { Timeframe } from '@/lib/contract'

export type Theme = 'dark' | 'light'
export type Palette = 'standard' | 'colorblind'

export const TIMEFRAMES: readonly Timeframe[] = ['15m', '1h', '4h', '1d', '1w']

interface UiState {
  theme: Theme
  palette: Palette
  timeframe: Timeframe
  showGaps: boolean
  showFvgs: boolean
  copilotOpen: boolean
  setTheme: (theme: Theme) => void
  setPalette: (palette: Palette) => void
  setTimeframe: (timeframe: Timeframe) => void
  toggleGaps: () => void
  toggleFvgs: () => void
  setCopilotOpen: (open: boolean) => void
}

/** UI state only. Server state belongs to TanStack Query. */
export const useUi = create<UiState>()(
  persist(
    (set) => ({
      theme: 'dark',
      palette: 'standard',
      timeframe: '1d',
      showGaps: true,
      showFvgs: true,
      copilotOpen: false,
      setTheme: (theme) => set({ theme }),
      setPalette: (palette) => set({ palette }),
      setTimeframe: (timeframe) => set({ timeframe }),
      toggleGaps: () => set((s) => ({ showGaps: !s.showGaps })),
      toggleFvgs: () => set((s) => ({ showFvgs: !s.showFvgs })),
      setCopilotOpen: (copilotOpen) => set({ copilotOpen }),
    }),
    {
      name: 'swellchart-ui',
      partialize: ({ theme, palette, timeframe, showGaps, showFvgs }) => ({
        theme,
        palette,
        timeframe,
        showGaps,
        showFvgs,
      }),
    },
  ),
)

/** Applies theme and palette to <html>, where the design tokens read them. */
export function applyAppearance(theme: Theme, palette: Palette, root = document.documentElement) {
  root.classList.toggle('dark', theme === 'dark')
  if (palette === 'colorblind') root.dataset.palette = 'colorblind'
  else delete root.dataset.palette
}
