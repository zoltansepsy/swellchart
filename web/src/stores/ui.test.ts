import { beforeEach, describe, expect, it } from 'vitest'

import { useUi } from '@/stores/ui'

beforeEach(() => {
  useUi.setState(useUi.getInitialState(), true)
  localStorage.clear()
})

const get = () => useUi.getState()

describe('ui store', () => {
  it('starts calm: everything closed, 1d, overlays on', () => {
    expect(get()).toMatchObject({
      timeframe: '1d',
      instrument: null,
      showGaps: true,
      showFvgs: true,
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
        'panes',
        'drawerOpen',
        'drawerTab',
        'pivotSensitivity',
      ].sort(),
    )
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

  it('setDrawerTab also opens the drawer', () => {
    get().setDrawerTab('plans')
    expect(get()).toMatchObject({ drawerTab: 'plans', drawerOpen: true })
  })

  it('toggles the overlays', () => {
    get().toggleGaps()
    get().toggleFvgs()
    expect(get()).toMatchObject({ showGaps: false, showFvgs: false })
  })
})
