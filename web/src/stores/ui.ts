import { create } from 'zustand'
import { persist } from 'zustand/middleware'

import type { Timeframe } from '@/lib/contract'

export type Theme = 'dark' | 'light'
export type Palette = 'standard' | 'colorblind'
export type SelectionKind = 'scenario' | 'plan' | 'gap'
export interface Selection {
  kind: SelectionKind
  id: string
}
export type DrawerTab = 'gaps' | 'plans'
export type SidePanel = 'closed' | 'watchlist' | 'details'

/** Keys 1 to 5 in this order (spec: Interaction). */
export const TIMEFRAMES: readonly Timeframe[] = ['15m', '1h', '4h', '1d', '1w']

interface UiState {
  theme: Theme
  palette: Palette
  /** Instrument key such as BTCUSDT@binance-spot; null until the instruments load. */
  instrument: string | null
  timeframe: Timeframe
  showGaps: boolean
  showFvgs: boolean
  selection: Selection | null
  /** Ranked scenario ids that [ and ] step through. Set by the scenario screens. */
  scenarioOrder: readonly string[]
  /** Desktop inspector, laid over the chart's right edge. */
  inspectorOpen: boolean
  /** Desktop bottom drawer. */
  drawerOpen: boolean
  drawerTab: DrawerTab
  /** Tablet side panel. */
  sidePanel: SidePanel
  detailSheetOpen: boolean
  marketSheetOpen: boolean
  copilotOpen: boolean
  paletteOpen: boolean

  setTheme: (theme: Theme) => void
  setPalette: (palette: Palette) => void
  setInstrument: (key: string) => void
  setTimeframe: (timeframe: Timeframe) => void
  toggleGaps: () => void
  toggleFvgs: () => void
  /** Selects one item and opens whichever detail surface the current layout shows. */
  select: (selection: Selection) => void
  clearSelection: () => void
  setScenarioOrder: (ids: readonly string[]) => void
  cycleScenario: (step: 1 | -1) => void
  setInspectorOpen: (open: boolean) => void
  setDrawerOpen: (open: boolean) => void
  setDrawerTab: (tab: DrawerTab) => void
  setSidePanel: (panel: SidePanel) => void
  setDetailSheetOpen: (open: boolean) => void
  setMarketSheetOpen: (open: boolean) => void
  setCopilotOpen: (open: boolean) => void
  setPaletteOpen: (open: boolean) => void
}

/** UI state only. Server state belongs to TanStack Query. */
export const useUi = create<UiState>()(
  persist(
    (set, get) => ({
      theme: 'dark',
      palette: 'standard',
      instrument: null,
      timeframe: '1d',
      showGaps: true,
      showFvgs: true,
      selection: null,
      scenarioOrder: [],
      inspectorOpen: false,
      drawerOpen: false,
      drawerTab: 'gaps',
      sidePanel: 'closed',
      detailSheetOpen: false,
      marketSheetOpen: false,
      copilotOpen: false,
      paletteOpen: false,

      setTheme: (theme) => set({ theme }),
      setPalette: (palette) => set({ palette }),
      setInstrument: (key) => {
        if (key === get().instrument) return
        set({ instrument: key, selection: null, scenarioOrder: [], detailSheetOpen: false })
      },
      setTimeframe: (timeframe) => {
        const state = get()
        if (timeframe === state.timeframe) return
        const dropSelection = state.selection?.kind === 'scenario'
        set({
          timeframe,
          scenarioOrder: [],
          ...(dropSelection ? { selection: null, detailSheetOpen: false } : {}),
        })
      },
      toggleGaps: () => set((s) => ({ showGaps: !s.showGaps })),
      toggleFvgs: () => set((s) => ({ showFvgs: !s.showFvgs })),
      select: (selection) =>
        set({ selection, inspectorOpen: true, sidePanel: 'details', detailSheetOpen: true }),
      clearSelection: () =>
        set((s) => ({
          selection: null,
          detailSheetOpen: false,
          sidePanel: s.sidePanel === 'details' ? 'closed' : s.sidePanel,
        })),
      setScenarioOrder: (scenarioOrder) => set({ scenarioOrder }),
      cycleScenario: (step) => {
        const { scenarioOrder: order, selection, select } = get()
        if (order.length === 0) return
        const current = selection?.kind === 'scenario' ? order.indexOf(selection.id) : -1
        let next: number
        if (current === -1) next = step === 1 ? 0 : order.length - 1
        else next = (current + step + order.length) % order.length
        select({ kind: 'scenario', id: order[next]! })
      },
      setInspectorOpen: (inspectorOpen) => set({ inspectorOpen }),
      setDrawerOpen: (drawerOpen) => set({ drawerOpen }),
      setDrawerTab: (drawerTab) => set({ drawerTab, drawerOpen: true }),
      setSidePanel: (sidePanel) => set({ sidePanel }),
      setDetailSheetOpen: (detailSheetOpen) => set({ detailSheetOpen }),
      setMarketSheetOpen: (marketSheetOpen) => set({ marketSheetOpen }),
      setCopilotOpen: (copilotOpen) => set({ copilotOpen }),
      setPaletteOpen: (paletteOpen) => set({ paletteOpen }),
    }),
    {
      name: 'swellchart-ui',
      partialize: ({
        theme,
        palette,
        instrument,
        timeframe,
        showGaps,
        showFvgs,
        inspectorOpen,
        drawerOpen,
        drawerTab,
      }) => ({
        theme,
        palette,
        instrument,
        timeframe,
        showGaps,
        showFvgs,
        inspectorOpen,
        drawerOpen,
        drawerTab,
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
