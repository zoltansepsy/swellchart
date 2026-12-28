import { beforeEach, describe, expect, it } from 'vitest'

import { resetStores } from '@/test/fixtures'
import { useCopilot } from '@/stores/copilot'
import { useUi } from '@/stores/ui'

beforeEach(resetStores)

const get = () => useUi.getState()

describe('ui store', () => {
  it('starts calm: everything closed, 1d, overlays on', () => {
    expect(get()).toMatchObject({
      timeframe: '1d',
      instrument: null,
      showGaps: true,
      showFvgs: true,
      showTrendFilter: true,
      selection: null,
      inspectorOpen: false,
      drawerOpen: false,
      drawerTab: 'gaps',
      pivotSensitivity: 'off',
      sidePanel: 'closed',
      detailSheetOpen: false,
      marketSheetOpen: false,
    })
  })

  it('saves exactly the persisted keys', () => {
    get().setInstrument('BTCUSDT@binance-spot')
    get().select({ kind: 'plan', id: 'p1' })
    const saved = JSON.parse(localStorage.getItem('swellchart-ui')!).state
    expect(Object.keys(saved).sort()).toEqual(
      [
        'theme',
        'palette',
        'instrument',
        'timeframe',
        'showGaps',
        'showFvgs',
        'showScenarios',
        'showPositions',
        'showRoadMap',
        'showTrendFilter',
        'showReleases',
        'showNews',
        'showMoves',
        'logScale',
        'panes',
        'drawerOpen',
        'drawerTab',
        'pivotSensitivity',
        'chartLayout',
      ].sort(),
    )
  })

  it('turns the trend strip off and keeps that', () => {
    get().toggleTrendFilter()
    expect(get().showTrendFilter).toBe(false)
    expect(JSON.parse(localStorage.getItem('swellchart-ui')!).state.showTrendFilter).toBe(false)
  })

  it('shows the release marks until they are switched off', () => {
    expect(get().showReleases).toBe(true)
    get().toggleReleases()
    expect(get().showNews).toBe(true)
    get().toggleNews()
    expect(JSON.parse(localStorage.getItem('swellchart-ui')!).state.showNews).toBe(false)
    expect(JSON.parse(localStorage.getItem('swellchart-ui')!).state.showReleases).toBe(false)
  })

  it('saves the chart layout and starts with one chart', () => {
    expect(get().chartLayout).toBe('single')
    get().setChartLayout('grid')
    expect(JSON.parse(localStorage.getItem('swellchart-ui')!).state.chartLayout).toBe('grid')
  })

  it('setTimeframe keeps a scenario selection in the desktop grid only', () => {
    get().setChartLayout('grid')
    get().select({ kind: 'scenario', id: 's1' })
    get().setTimeframe('4h')
    expect(get().selection).toEqual({ kind: 'scenario', id: 's1' })
    get().setLayoutMode('tablet')
    get().setTimeframe('1h')
    expect(get().selection).toBeNull()
    get().setLayoutMode('desktop')
    get().setChartLayout('single')
    get().select({ kind: 'scenario', id: 's1' })
    get().setTimeframe('1d')
    expect(get().selection).toBeNull()
  })

  it('shows volume only by default, toggles panes and saves them', () => {
    expect(get().panes).toEqual({ volume: true, rsi: false, macd: false })
    get().togglePane('rsi')
    get().togglePane('volume')
    expect(get().panes).toEqual({ volume: false, rsi: true, macd: false })
    const saved = JSON.parse(localStorage.getItem('swellchart-ui')!).state
    expect(saved.panes).toEqual({ volume: false, rsi: true, macd: false })
  })

  it('setTimeframe clears a scenario selection and the order, but keeps a gap or plan', () => {
    get().setScenarioOrder(['a', 'b'])
    get().select({ kind: 'scenario', id: 'a' })
    get().setTimeframe('4h')
    expect(get()).toMatchObject({ timeframe: '4h', selection: null, scenarioOrder: [] })

    get().setScenarioOrder(['a'])
    get().select({ kind: 'gap', id: 'g1' })
    get().setTimeframe('1h')
    expect(get().selection).toEqual({ kind: 'gap', id: 'g1' })
    expect(get().scenarioOrder).toEqual([])
  })

  it('setTimeframe to the same value does nothing', () => {
    get().setScenarioOrder(['a'])
    get().setTimeframe('1d')
    expect(get().scenarioOrder).toEqual(['a'])
  })

  it('setInstrument clears any selection', () => {
    get().setInstrument('A@x-spot')
    get().select({ kind: 'plan', id: 'p1' })
    get().setInstrument('A@x-spot')
    expect(get().selection).not.toBeNull()
    get().setInstrument('B@x-spot')
    expect(get()).toMatchObject({ instrument: 'B@x-spot', selection: null, scenarioOrder: [] })
  })

  it('select opens only the surface of the current layout', () => {
    get().select({ kind: 'scenario', id: 's1' })
    expect(get()).toMatchObject({
      inspectorOpen: true,
      sidePanel: 'closed',
      detailSheetOpen: false,
    })
    useUi.setState(useUi.getInitialState(), true)
    get().setLayoutMode('tablet')
    get().select({ kind: 'scenario', id: 's1' })
    expect(get()).toMatchObject({
      inspectorOpen: false,
      sidePanel: 'details',
      detailSheetOpen: false,
    })
    useUi.setState(useUi.getInitialState(), true)
    get().setLayoutMode('phone')
    get().select({ kind: 'scenario', id: 's1' })
    expect(get()).toMatchObject({
      inspectorOpen: false,
      sidePanel: 'closed',
      detailSheetOpen: true,
    })
  })

  it('closing a details surface closes the others, and clearSelection closes all', () => {
    useUi.setState({ inspectorOpen: true, sidePanel: 'details', detailSheetOpen: true })
    get().setInspectorOpen(false)
    expect(get()).toMatchObject({
      inspectorOpen: false,
      sidePanel: 'closed',
      detailSheetOpen: false,
    })
    useUi.setState({ inspectorOpen: true, sidePanel: 'details', detailSheetOpen: true })
    get().setSidePanel('closed')
    expect(get()).toMatchObject({
      inspectorOpen: false,
      sidePanel: 'closed',
      detailSheetOpen: false,
    })
    useUi.setState({ inspectorOpen: true, sidePanel: 'details', detailSheetOpen: true })
    get().setDetailSheetOpen(false)
    expect(get()).toMatchObject({
      inspectorOpen: false,
      sidePanel: 'closed',
      detailSheetOpen: false,
    })
    get().select({ kind: 'plan', id: 'p' })
    get().clearSelection()
    expect(get()).toMatchObject({ selection: null, inspectorOpen: false })
  })

  it('does not save the inspector state', () => {
    get().setInspectorOpen(true)
    const saved = JSON.parse(localStorage.getItem('swellchart-ui')!).state
    expect(saved).not.toHaveProperty('inspectorOpen')
  })

  it('clearSelection leaves the watchlist side panel alone', () => {
    get().setSidePanel('watchlist')
    get().clearSelection()
    expect(get().sidePanel).toBe('watchlist')
  })

  describe('cycleScenario', () => {
    it('does nothing without a ranked order', () => {
      get().cycleScenario(1)
      expect(get().selection).toBeNull()
    })
    it('starts at the first (forward) or last (backward)', () => {
      get().setScenarioOrder(['a', 'b', 'c'])
      get().cycleScenario(1)
      expect(get().selection).toEqual({ kind: 'scenario', id: 'a' })
      get().clearSelection()
      get().cycleScenario(-1)
      expect(get().selection).toEqual({ kind: 'scenario', id: 'c' })
    })
    it('steps and wraps', () => {
      get().setScenarioOrder(['a', 'b', 'c'])
      get().select({ kind: 'scenario', id: 'c' })
      get().cycleScenario(1)
      expect(get().selection?.id).toBe('a')
      get().cycleScenario(-1)
      expect(get().selection?.id).toBe('c')
    })
    it('steps from the highlighted count when the selection left the order', () => {
      // The chart highlights rank 1 ('a') for a selection that is no longer current, so `]` goes
      // to 'b', not back to 'a'.
      get().setScenarioOrder(['a', 'b', 'c'], 'a')
      get().select({ kind: 'scenario', id: 'departed' })
      get().cycleScenario(1)
      expect(get().selection?.id).toBe('b')
    })
    it('treats an unknown or non-scenario selection as nothing selected', () => {
      get().setScenarioOrder(['a', 'b'])
      get().select({ kind: 'scenario', id: 'zzz' })
      get().cycleScenario(1)
      expect(get().selection?.id).toBe('a')
      get().select({ kind: 'gap', id: 'a' })
      get().cycleScenario(-1)
      expect(get().selection).toEqual({ kind: 'scenario', id: 'b' })
    })
  })

  describe('wave counts', () => {
    it('cycles from the implicit (highlighted) count when nothing is selected', () => {
      get().setScenarioOrder(['a', 'b', 'c', 'd', 'e'], 'a')
      get().cycleScenario(1)
      expect(get().selection?.id).toBe('b')
      get().clearSelection()
      get().cycleScenario(-1)
      expect(get().selection?.id).toBe('e')
    })
    it('a selection wins over the implicit count', () => {
      get().setScenarioOrder(['a', 'b', 'c'], 'a')
      get().select({ kind: 'scenario', id: 'c' })
      get().cycleScenario(1)
      expect(get().selection?.id).toBe('a')
    })
    it('setScenarioOrder without an implicit clears it; instrument and timeframe reset it', () => {
      get().setScenarioOrder(['a', 'b'], 'a')
      expect(get().scenarioImplicit).toBe('a')
      get().setScenarioOrder(['a', 'b'])
      expect(get().scenarioImplicit).toBeNull()
      get().setScenarioOrder(['a', 'b'], 'a')
      get().setTimeframe('4h')
      expect(get().scenarioImplicit).toBeNull()
      get().setScenarioOrder(['a', 'b'], 'a')
      get().setInstrument('ES@cme-continuous')
      expect(get().scenarioImplicit).toBeNull()
    })
    it('explain opens the copilot and hands the topic to the chat', () => {
      get().explain({ kind: 'scenario', id: 'a', title: 'Impulse up (1d)' })
      expect(get().copilotOpen).toBe(true)
      expect(useCopilot.getState().drafts['new-1']).toMatchObject({ topic: { id: 'a' } })
      get().setCopilotOpen(false)
      expect(useCopilot.getState().drafts).toEqual({})
    })

    it('the copilot covers the inspector or side panel and closing brings it back', () => {
      for (const [mode, panel] of [
        ['desktop', 'inspector'],
        ['tablet', 'watchlist'],
        ['tablet', 'details'],
      ] as const) {
        resetStores()
        get().setLayoutMode(mode)
        if (panel === 'inspector') get().setInspectorOpen(true)
        else get().setSidePanel(panel)
        get().setCopilotOpen(true)
        expect(get()).toMatchObject({
          copilotOpen: true,
          inspectorOpen: false,
          sidePanel: 'closed',
          underCopilot: panel,
        })
        get().setCopilotOpen(false)
        expect(get()).toMatchObject({
          copilotOpen: false,
          underCopilot: null,
          inspectorOpen: panel === 'inspector',
          sidePanel: panel === 'inspector' ? 'closed' : panel,
        })
      }
    })

    it('the last thing asked for takes the right edge, except on phone', () => {
      for (const act of [
        () => get().select({ kind: 'gap', id: '1' }),
        () => get().setInspectorOpen(true),
      ]) {
        get().setCopilotOpen(true)
        act()
        expect(get()).toMatchObject({ copilotOpen: false, underCopilot: null })
      }
      get().setLayoutMode('tablet')
      get().setCopilotOpen(true)
      get().setSidePanel('watchlist')
      expect(get().copilotOpen).toBe(false)
      get().setLayoutMode('phone')
      get().setCopilotOpen(true)
      get().select({ kind: 'gap', id: '1' })
      expect(get().copilotOpen).toBe(true)
    })

    it('a cleared selection does not come back when the copilot closes', () => {
      get().select({ kind: 'gap', id: '1' })
      get().setCopilotOpen(true)
      get().clearSelection()
      get().setCopilotOpen(false)
      expect(get().inspectorOpen).toBe(false)
    })
    it('showScenarios is on, toggles and is saved', () => {
      expect(get().showScenarios).toBe(true)
      get().toggleScenarios()
      expect(get().showScenarios).toBe(false)
      const saved = JSON.parse(localStorage.getItem('swellchart-ui')!).state
      expect(saved.showScenarios).toBe(false)
      expect(saved).not.toHaveProperty('underCopilot')
      expect(saved).not.toHaveProperty('scenarioImplicit')
    })
  })

  it('setDrawerTab also opens the drawer', () => {
    get().setDrawerTab('plans')
    expect(get()).toMatchObject({ drawerTab: 'plans', drawerOpen: true })
    get().setDrawerTab('news')
    expect(get().drawerTab).toBe('news')
  })

  it('toggles the overlays', () => {
    get().toggleGaps()
    get().toggleFvgs()
    expect(get()).toMatchObject({ showGaps: false, showFvgs: false })
  })

  it('shows positions unless switched off, also for a state saved before the switch', async () => {
    localStorage.setItem(
      'swellchart-ui',
      JSON.stringify({ state: { showGaps: false }, version: 0 }),
    )
    await useUi.persist.rehydrate()
    expect(get()).toMatchObject({ showGaps: false, showPositions: true })
    get().togglePositions()
    expect(JSON.parse(localStorage.getItem('swellchart-ui')!).state.showPositions).toBe(false)
  })
})

describe('road map and log scale', () => {
  const get = () => useUi.getState()
  beforeEach(resetStores)

  it('keeps the toggles, not the fit', () => {
    get().toggleLogScale()
    get().fitRoadMap(7)
    const saved = JSON.parse(localStorage.getItem('swellchart-ui')!).state
    expect(saved).toMatchObject({ logScale: true, showRoadMap: true })
    expect(saved.roadMapFit).toBeUndefined()
  })

  it('showing the whole map turns it on and takes the timeframe it is given', () => {
    get().toggleRoadMap()
    get().fitRoadMap(7)
    const { seq } = get().roadMapFit!
    expect(get().showRoadMap).toBe(true)
    get().resolveRoadMapFit(seq, '1w')
    expect(get()).toMatchObject({ timeframe: '1w', roadMapFit: { id: 7, timeframe: '1w', seq } })
  })

  it('ignores the answer to an older request', () => {
    get().fitRoadMap(7)
    const { seq } = get().roadMapFit!
    get().fitRoadMap(7)
    get().resolveRoadMapFit(seq, '1w')
    expect(get().roadMapFit?.timeframe).toBeNull()
  })

  it('ends the fit with another instrument or timeframe', () => {
    get().fitRoadMap(7)
    get().setInstrument('BTCUSDT@bybit-perp')
    expect(get().roadMapFit).toBeNull()
    get().fitRoadMap(7)
    get().setTimeframe('4h')
    expect(get().roadMapFit).toBeNull()
  })
})
