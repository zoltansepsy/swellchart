import { create } from 'zustand'
import { persist } from 'zustand/middleware'

import type { LayoutMode } from '@/app/layout'
import type { Timeframe } from '@/lib/contract'
import type { Sensitivity } from '@/lib/pivots'

export type Theme = 'dark' | 'light'
export type Palette = 'standard' | 'colorblind'
export type SelectionKind = 'scenario' | 'plan' | 'gap'
export interface Selection {
  kind: SelectionKind
  id: string
}
export type ChartPane = 'volume' | 'rsi' | 'macd'
export type DrawerTab = 'gaps' | 'plans'
export type SidePanel = 'closed' | 'watchlist' | 'details'
export type PivotChoice = 'off' | Sensitivity
/** One chart, or the 2 × 2 timeframe grid (desktop only; narrower layouts keep one chart). */
export type ChartLayout = 'single' | 'grid'

/** What the copilot drawer was opened to explain; its answer arrives with #32. */
export interface CopilotTopic {
  kind: 'scenario'
  id: string
  title: string
}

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
  /** The wave counts drawn on the chart. */
  showScenarios: boolean
  /** Indicator panes under the price chart. */
  panes: Record<ChartPane, boolean>
  selection: Selection | null
  /** Ranked scenario ids that [ and ] step through. Set by the scenario screens. */
  scenarioOrder: readonly string[]
  /** The count highlighted without a selection (rank 1 on the chart); [ and ] start from it. */
  scenarioImplicit: string | null
  /** The current layout, set by the app shell: a selection opens only that layout's surface. */
  layoutMode: LayoutMode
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
  /** Set by Explain; not persisted. */
  copilotTopic: CopilotTopic | null
  paletteOpen: boolean
  /** Swing pivots on the chart: off, or one sensitivity. */
  pivotSensitivity: PivotChoice
  chartLayout: ChartLayout

  setLayoutMode: (mode: LayoutMode) => void
  setTheme: (theme: Theme) => void
  setPalette: (palette: Palette) => void
  setInstrument: (key: string) => void
  setTimeframe: (timeframe: Timeframe) => void
  toggleGaps: () => void
  toggleFvgs: () => void
  toggleScenarios: () => void
  togglePane: (pane: ChartPane) => void
  /** Selects one item and opens whichever detail surface the current layout shows. */
  select: (selection: Selection) => void
  clearSelection: () => void
  setScenarioOrder: (ids: readonly string[], implicit?: string | null) => void
  cycleScenario: (step: 1 | -1) => void
  setInspectorOpen: (open: boolean) => void
  setDrawerOpen: (open: boolean) => void
  setDrawerTab: (tab: DrawerTab) => void
  setSidePanel: (panel: SidePanel) => void
  setDetailSheetOpen: (open: boolean) => void
  setMarketSheetOpen: (open: boolean) => void
  setCopilotOpen: (open: boolean) => void
  /** Opens the copilot drawer on a topic. */
  explain: (topic: CopilotTopic) => void
  setPaletteOpen: (open: boolean) => void
  setPivotSensitivity: (choice: PivotChoice) => void
  setChartLayout: (layout: ChartLayout) => void
}

/** Closes every details surface (inspector, side panel's details, phone sheet). */
function closeDetails(state: Pick<UiState, 'sidePanel'>) {
  return {
    inspectorOpen: false,
    detailSheetOpen: false,
    sidePanel: state.sidePanel === 'details' ? ('closed' as const) : state.sidePanel,
  }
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
      showScenarios: true,
      panes: { volume: true, rsi: false, macd: false },
      selection: null,
      scenarioOrder: [],
      scenarioImplicit: null,
      layoutMode: 'desktop',
      inspectorOpen: false,
      drawerOpen: false,
      drawerTab: 'gaps',
      sidePanel: 'closed',
      detailSheetOpen: false,
      marketSheetOpen: false,
      copilotOpen: false,
      copilotTopic: null,
      paletteOpen: false,
      pivotSensitivity: 'off',
      chartLayout: 'single',

      setLayoutMode: (layoutMode) => set({ layoutMode }),
      setTheme: (theme) => set({ theme }),
      setPalette: (palette) => set({ palette }),
      setInstrument: (key) => {
        if (key === get().instrument) return
        set({
          instrument: key,
          selection: null,
          scenarioOrder: [],
          scenarioImplicit: null,
          detailSheetOpen: false,
        })
      },
      setTimeframe: (timeframe) => {
        const state = get()
        if (timeframe === state.timeframe) return
        // The grid shows the selected count's tree on every timeframe, so it keeps the selection.
        const dropSelection =
          state.selection?.kind === 'scenario' &&
          !(state.chartLayout === 'grid' && state.layoutMode === 'desktop')
        set({
          timeframe,
          scenarioOrder: [],
          scenarioImplicit: null,
          ...(dropSelection ? { selection: null, detailSheetOpen: false } : {}),
        })
      },
      toggleGaps: () => set((s) => ({ showGaps: !s.showGaps })),
      toggleFvgs: () => set((s) => ({ showFvgs: !s.showFvgs })),
      toggleScenarios: () => set((s) => ({ showScenarios: !s.showScenarios })),
      togglePane: (pane) => set((s) => ({ panes: { ...s.panes, [pane]: !s.panes[pane] } })),
      select: (selection) => {
        const mode = get().layoutMode
        set({
          selection,
          inspectorOpen: mode === 'desktop',
          sidePanel:
            mode === 'tablet'
              ? 'details'
              : get().sidePanel === 'details'
                ? 'closed'
                : get().sidePanel,
          detailSheetOpen: mode === 'phone',
        })
      },
      clearSelection: () => set((s) => ({ selection: null, ...closeDetails(s) })),
      setScenarioOrder: (scenarioOrder, implicit = null) =>
        set({ scenarioOrder, scenarioImplicit: implicit }),
      cycleScenario: (step) => {
        const { scenarioOrder: order, scenarioImplicit, selection, select } = get()
        if (order.length === 0) return
        const selected = selection?.kind === 'scenario' ? selection.id : null
        // A selection that is not in the order (a count that left the top 20) steps from the
        // count the chart highlights instead.
        const id = selected !== null && order.includes(selected) ? selected : scenarioImplicit
        const current = id === null ? -1 : order.indexOf(id)
        let next: number
        if (current === -1) next = step === 1 ? 0 : order.length - 1
        else next = (current + step + order.length) % order.length
        select({ kind: 'scenario', id: order[next]! })
      },
      // Closing a details surface closes the others too, so resizing the window never brings the
      // same details back in another surface.
      setInspectorOpen: (inspectorOpen) =>
        set((s) => (inspectorOpen ? { inspectorOpen } : closeDetails(s))),
      setDrawerOpen: (drawerOpen) => set({ drawerOpen }),
      setDrawerTab: (drawerTab) => set({ drawerTab, drawerOpen: true }),
      setSidePanel: (sidePanel) =>
        set((s) => (sidePanel === 'details' ? { sidePanel } : { ...closeDetails(s), sidePanel })),
      setDetailSheetOpen: (detailSheetOpen) =>
        set((s) => (detailSheetOpen ? { detailSheetOpen } : closeDetails(s))),
      setMarketSheetOpen: (marketSheetOpen) => set({ marketSheetOpen }),
      // Closing the drawer forgets what it was opened for.
      setCopilotOpen: (copilotOpen) =>
        set(copilotOpen ? { copilotOpen } : { copilotOpen, copilotTopic: null }),
      explain: (copilotTopic) => set({ copilotTopic, copilotOpen: true }),
      setPaletteOpen: (paletteOpen) => set({ paletteOpen }),
      setPivotSensitivity: (pivotSensitivity) => set({ pivotSensitivity }),
      setChartLayout: (chartLayout) => set({ chartLayout }),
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
        showScenarios,
        panes,
        drawerOpen,
        drawerTab,
        pivotSensitivity,
        chartLayout,
      }) => ({
        theme,
        palette,
        instrument,
        timeframe,
        showGaps,
        showFvgs,
        showScenarios,
        panes,
        drawerOpen,
        drawerTab,
        pivotSensitivity,
        chartLayout,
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
