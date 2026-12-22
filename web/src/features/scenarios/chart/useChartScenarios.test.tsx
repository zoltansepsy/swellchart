import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, renderHook } from '@testing-library/react'
import type { ReactNode } from 'react'
import { beforeEach, describe, expect, it } from 'vitest'

import { useChartScenarios } from '@/features/scenarios/chart/useChartScenarios'
import { fixtureBars } from '@/test/candles'
import { resetStores } from '@/test/fixtures'
import { fixtureScenarios, seedScenarioQueries } from '@/test/scenarioFixtures'
import { useUi } from '@/stores/ui'

const INSTRUMENT = 'BTCUSDT@binance-spot'
const scenarios = fixtureScenarios({ bars: fixtureBars({ count: 300, tf: '1d' }), tf: '1d' })

function setup(enabled = true) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  seedScenarioQueries(client, { instrument: INSTRUMENT, tf: '1d', scenarios })
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  )
  return renderHook(() => useChartScenarios(INSTRUMENT, '1d', { enabled }), { wrapper })
}

const select = (id: string) => act(() => useUi.getState().select({ kind: 'scenario', id }))

beforeEach(resetStores)

describe('useChartScenarios', () => {
  it('highlights rank 1 without a selection and draws the top five', () => {
    const { result } = setup()
    expect(result.current.status).toBe('success')
    expect(result.current.highlighted?.rank).toBe(1)
    expect(result.current.top).toHaveLength(5)
    expect(result.current.shown).toEqual(result.current.top)
    expect(result.current.extra).toBeNull()
    expect(result.current.all).toHaveLength(scenarios.length)
  })

  it('highlights the selected count and adds it as a sixth when it ranks lower', () => {
    const { result } = setup()
    select(scenarios[1]!.scenario_id)
    expect(result.current.highlighted?.scenario_id).toBe(scenarios[1]!.scenario_id)
    expect(result.current.extra).toBeNull()
    select(scenarios[6]!.scenario_id)
    expect(result.current.highlighted?.rank).toBe(7)
    expect(result.current.extra?.rank).toBe(7)
    expect(result.current.shown).toHaveLength(6)
  })

  it('falls back to rank 1 when the selected count is not among the current ones', () => {
    const { result } = setup()
    select('a-count-that-left')
    expect(result.current.highlighted?.rank).toBe(1)
    expect(result.current.extra).toBeNull()
    expect(result.current.shown).toHaveLength(5)
  })

  it('gives [ and ] the top five, starting from rank 1, and clears them on unmount', () => {
    const { unmount } = setup()
    expect(useUi.getState().scenarioOrder).toEqual(scenarios.slice(0, 5).map((s) => s.scenario_id))
    expect(useUi.getState().scenarioImplicit).toBe(scenarios[0]!.scenario_id)
    unmount()
    expect(useUi.getState().scenarioOrder).toEqual([])
    expect(useUi.getState().scenarioImplicit).toBeNull()
  })

  it('reports nothing while it is off', () => {
    const { result } = setup(false)
    expect(result.current.all).toEqual([])
    expect(result.current.highlighted).toBeNull()
    expect(result.current.status).toBe('pending')
  })

  it('selects through the shared selection', () => {
    const { result } = setup()
    act(() => result.current.select(scenarios[3]!.scenario_id))
    expect(useUi.getState().selection).toEqual({
      kind: 'scenario',
      id: scenarios[3]!.scenario_id,
    })
  })
})
