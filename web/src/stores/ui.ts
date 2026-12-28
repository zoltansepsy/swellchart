import { create } from 'zustand'
import { persist } from 'zustand/middleware'

import type { LayoutMode } from '@/app/layout'
import type { Timeframe } from '@/lib/contract'
import type { Sensitivity } from '@/lib/pivots'
import { useCopilot, type CopilotTopic } from '@/stores/copilot'

export type Theme = 'dark' | 'light'
export type Palette = 'standard' | 'colorblind'
export type SelectionKind = 'scenario' | 'plan' | 'gap' | 'roadmap'
export interface Selection {
  kind: SelectionKind
  id: string
}
export type ChartPane = 'volume' | 'rsi' | 'macd'
export type DrawerTab = 'gaps' | 'plans' | 'news'
export type SidePanel = 'closed' | 'watchlist' | 'details'
export type PivotChoice = 'off' | Sensitivity
/** One chart, or the 2 × 2 timeframe grid (desktop only; narrower layouts keep one chart). */
export type ChartLayout = 'single' | 'grid'

/** "Whole map": the view fitted to a road map. A null timeframe is still to be chosen. */
export interface RoadMapFit {
  id: number
  timeframe: Timeframe | null
  /** Grows with every request, so that the chart acts once on each. */
  seq: number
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
  /** The open Bybit positions on the chart. */
  showPositions: boolean
  /** The road map on the chart. */
  showRoadMap: boolean
  /** The trend filter's strip under the daily and weekly chart. */
  showTrendFilter: boolean
  /** The release marks on the chart. */
  showReleases: boolean
  /** The news marks on the chart. */
  showNews: boolean
  showMoves: boolean
  /** A logarithmic price scale, on every chart. */
  logScale: boolean
  /** Not persisted. */
  roadMapFit: RoadMapFit | null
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
  /** Desktop and tablet: the panel the copilot covers, brought back when it closes. Not persisted. */
  underCopilot: 'inspector' | 'watchlist' | 'details' | null
  paletteOpen: boolean
  /** Swing pivots on the chart: off, or one sensitivity. */
  pivotSensitivity: PivotChoice
  chartLayout: ChartLayout
  /** The chart screen has painted once since the page loaded. Not persisted. */
  chartPainted: boolean

  setLayoutMode: (mode: LayoutMode) => void
  setTheme: (theme: Theme) => void
  setPalette: (palette: Palette) => void
  setInstrument: (key: string) => void
  setTimeframe: (timeframe: Timeframe) => void
  toggleGaps: () => void
  toggleFvgs: () => void
  toggleScenarios: () => void
  togglePositions: () => void
  toggleRoadMap: () => void
  toggleTrendFilter: () => void
  toggleReleases: () => void
  toggleNews: () => void
  toggleMoves: () => void
  toggleLogScale: () => void
  /** Shows the whole of a road map, on the timeframe that can hold it. */
  fitRoadMap: (id: number) => void
  resolveRoadMapFit: (seq: number, timeframe: Timeframe) => void
  endRoadMapFit: () => void
  togglePane: (pane: ChartPane) => void
  /** Selects one item and opens whichever detail surface the current layout shows. */
  select: (selection: Selection) => void
  /** Chooses without opening any details: the phone's count chips. */
  choose: (selection: Selection) => void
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
  /** Puts the copilot back on top of whatever a selection just opened, without asking for focus. */
  raiseCopilot: () => void
  /** Opens the copilot on a topic, with a question ready to send. */
  explain: (topic: CopilotTopic) => void
  setPaletteOpen: (open: boolean) => void
  setPivotSensitivity: (choice: PivotChoice) => void
  setChartLayout: (layout: ChartLayout) => void
}

/** Numbers the fits, also after one has ended. */
let fits = 0

/** Closes every details surface (inspector, side panel's details, phone sheet). */
function closeDetails(state: Pick<UiState, 'sidePanel' | 'underCopilot'>) {
  const covered = state.underCopilot
  return {
    // A cleared selection must not come back when the copilot closes.
    underCopilot: covered === 'watchlist' ? covered : null,
    inspectorOpen: false,
    detailSheetOpen: false,
    sidePanel: state.sidePanel === 'details' ? ('closed' as const) : state.sidePanel,
  }
}

/** The right edge shows one panel, the last one asked for: this closes the copilot without restoring. */
const uncopilot = { copilotOpen: false, underCopilot: null }

/** Desktop and tablet: the copilot takes the right edge; what it covers comes back when it closes. */
function cover(s: Pick<UiState, 'layoutMode' | 'inspectorOpen' | 'sidePanel'>) {
  if (s.layoutMode === 'desktop' && s.inspectorOpen) {
    return { inspectorOpen: false, underCopilot: 'inspector' as const }
  }
  if (s.layoutMode === 'tablet' && s.sidePanel !== 'closed') {
    return { sidePanel: 'closed' as const, underCopilot: s.sidePanel }
  }
  return {}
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
      showPositions: true,
      showRoadMap: true,
      showTrendFilter: true,
      showReleases: true,
      showNews: true,
      showMoves: true,
      logScale: false,
      roadMapFit: null,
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
      underCopilot: null,
      paletteOpen: false,
      pivotSensitivity: 'off',
      chartLayout: 'single',
      chartPainted: false,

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
          roadMapFit: null,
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
          roadMapFit: null,
          ...(dropSelection ? { selection: null, detailSheetOpen: false } : {}),
        })
      },
      toggleGaps: () => set((s) => ({ showGaps: !s.showGaps })),
      toggleFvgs: () => set((s) => ({ showFvgs: !s.showFvgs })),
      toggleScenarios: () => set((s) => ({ showScenarios: !s.showScenarios })),
      togglePositions: () => set((s) => ({ showPositions: !s.showPositions })),
      toggleRoadMap: () => set((s) => ({ showRoadMap: !s.showRoadMap })),
      toggleTrendFilter: () => set((s) => ({ showTrendFilter: !s.showTrendFilter })),
      toggleReleases: () => set((s) => ({ showReleases: !s.showReleases })),
      toggleNews: () => set((s) => ({ showNews: !s.showNews })),
      toggleMoves: () => set((s) => ({ showMoves: !s.showMoves })),
      toggleLogScale: () => set((s) => ({ logScale: !s.logScale })),
      fitRoadMap: (id) =>
        set({ roadMapFit: { id, timeframe: null, seq: ++fits }, showRoadMap: true }),
      resolveRoadMapFit: (seq, timeframe) => {
        const fit = get().roadMapFit
        if (fit?.seq !== seq) return
        get().setTimeframe(timeframe)
        // Set again: a change of timeframe ends a fit.
        set({ roadMapFit: { ...fit, timeframe } })
      },
      endRoadMapFit: () => set({ roadMapFit: null }),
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
          // On phone the sheets stack over the copilot; elsewhere they share the right edge.
          ...(mode === 'phone' ? {} : uncopilot),
        })
      },
      choose: (selection) => set({ selection }),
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
        set((s) => (inspectorOpen ? { inspectorOpen, ...uncopilot } : closeDetails(s))),
      setDrawerOpen: (drawerOpen) => set({ drawerOpen }),
      setDrawerTab: (drawerTab) => set({ drawerTab, drawerOpen: true }),
      setSidePanel: (sidePanel) =>
        set((s) => ({
          ...(sidePanel === 'details' ? { sidePanel } : { ...closeDetails(s), sidePanel }),
          ...(sidePanel === 'closed' ? {} : uncopilot),
        })),
      setDetailSheetOpen: (detailSheetOpen) =>
        set((s) => (detailSheetOpen ? { detailSheetOpen } : closeDetails(s))),
      setMarketSheetOpen: (marketSheetOpen) => set({ marketSheetOpen }),
      raiseCopilot: () => set((s) => ({ copilotOpen: true, ...cover(s) })),
      setCopilotOpen: (open) => {
        if (open) {
          if (!get().copilotOpen) useCopilot.getState().requestFocus()
          get().raiseCopilot()
          return
        }
        // Closing the drawer forgets what Explain filled in, unless it was edited.
        useCopilot.getState().settleDraftOnClose()
        set(({ underCopilot: under }) => ({
          ...uncopilot,
          ...(under === 'inspector' ? { inspectorOpen: true } : under ? { sidePanel: under } : {}),
        }))
      },
      explain: (topic) => {
        useCopilot.getState().explain(topic)
        get().setCopilotOpen(true)
      },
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
        showPositions,
        showRoadMap,
        showTrendFilter,
        showReleases,
        showNews,
        showMoves,
        logScale,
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
        showPositions,
        showRoadMap,
        showTrendFilter,
        showReleases,
        showNews,
        showMoves,
        logScale,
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
