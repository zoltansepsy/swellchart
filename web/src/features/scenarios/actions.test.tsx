import { renderHook } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { beforeEach, describe, expect, it } from 'vitest'

import { useReplay } from '@/features/mtf/replay/replayStore'
import { useCountActions } from '@/features/scenarios/actions'
import { useWholeCount } from '@/features/scenarios/chart/wholeCount'
import { fixtureBars } from '@/test/candles'
import { resetStores } from '@/test/fixtures'
import { fixtureScenarios } from '@/test/scenarioFixtures'
import { useUi } from '@/stores/ui'

const s = fixtureScenarios({ bars: fixtureBars({ count: 300, tf: '1d' }), tf: '1d' })[0]!
const actions = () => renderHook(useCountActions, { wrapper: MemoryRouter }).result.current

beforeEach(() => {
  resetStores()
  useWholeCount.getState().clear()
})

describe('show on chart', () => {
  it('turns the layer on, ends a replay, leaves the grid and closes the phone’s sheet', () => {
    useUi.setState({
      showScenarios: false,
      chartLayout: 'grid',
      layoutMode: 'phone',
      detailSheetOpen: true,
    })
    useReplay.getState().start(s.instrument, 0)
    actions().showOnChart(s)
    const ui = useUi.getState()
    expect(ui).toMatchObject({
      instrument: s.instrument,
      timeframe: '1d',
      showScenarios: true,
      chartLayout: 'single',
      detailSheetOpen: false,
      selection: { kind: 'scenario', id: s.scenario_id },
    })
    expect(useReplay.getState().instrument).toBeNull()
    expect(useWholeCount.getState().request?.scenario).toBe(s)
  })

  it('only selects the count for the grid and replay', () => {
    useUi.setState({ chartLayout: 'grid' })
    actions().openOnChart(s)
    expect(useUi.getState().chartLayout).toBe('grid')
    expect(useWholeCount.getState().request).toBeNull()
  })
})
