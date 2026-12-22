import { shouldRetry } from '@/lib/errors'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { renderHook, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import {
  findCachedScenario,
  scenarioDetailPath,
  scenarioKeys,
  scenarioListPath,
  useScenario,
  useScenarios,
} from '@/features/scenarios/api'
import { createInvalidationBatcher } from '@/features/live/invalidate'
import { fakeApi } from '@/test/fakeApi'
import { fixtureBars } from '@/test/candles'
import { fixtureDetail, fixtureScenarios, seedScenarioQueries } from '@/test/scenarioFixtures'

const INSTRUMENT = 'BTCUSDT@binance-spot'
const scenarios = fixtureScenarios({ bars: fixtureBars({ count: 300, tf: '1d' }), tf: '1d' })

function setup() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  )
  return { client, wrapper }
}

afterEach(() => vi.unstubAllGlobals())

describe('paths', () => {
  it('builds the list and detail paths', () => {
    expect(scenarioListPath(INSTRUMENT, '1d')).toBe(
      '/scenarios?instrument=BTCUSDT%40binance-spot&tf=1d',
    )
    expect(scenarioDetailPath('scn 1')).toBe('/scenarios/scn%201?history_limit=100')
  })
})

describe('fixtures', () => {
  it('make eight counts with ranks 1–8 that end at the latest swing', () => {
    expect(scenarios.map((s) => s.rank)).toEqual([1, 2, 3, 4, 5, 6, 7, 8])
    const first = scenarios[0]!
    expect(first.waves.at(-1)!.end.provisional).toBe(true)
    expect(first.waves.at(-1)!.confirmed).toBe(false)
    expect(scenarios.reduce((n, s) => n + s.relative_confidence, 0)).toBeCloseTo(1)
  })
})

describe('useScenarios', () => {
  it('fetches the current list and sorts it by rank', async () => {
    const shuffled = [scenarios[2]!, scenarios[0]!, scenarios[1]!]
    const calls = fakeApi({
      [`GET ${scenarioListPath(INSTRUMENT, '1d')}`]: [
        200,
        { instrument: INSTRUMENT, scenarios: shuffled },
      ],
    })
    const { wrapper } = setup()
    const { result } = renderHook(() => useScenarios(INSTRUMENT, '1d'), { wrapper })
    await waitFor(() => expect(result.current.isSuccess).toBe(true))
    expect(result.current.data!.map((s) => s.rank)).toEqual([1, 2, 3])
    expect(calls).toHaveLength(1)
  })

  it('does not fetch without an instrument or when disabled', () => {
    const calls = fakeApi({})
    const { wrapper } = setup()
    renderHook(() => useScenarios(null, '1d'), { wrapper })
    renderHook(() => useScenarios(INSTRUMENT, '1d', { enabled: false }), { wrapper })
    expect(calls).toHaveLength(0)
  })

  it('refetches when a scenario live event is batched', async () => {
    let n = 0
    fakeApi({
      [`GET ${scenarioListPath(INSTRUMENT, '1d')}`]: () => {
        n++
        return [200, { instrument: INSTRUMENT, scenarios: n === 1 ? [scenarios[0]!] : scenarios }]
      },
    })
    const { client, wrapper } = setup()
    const { result } = renderHook(() => useScenarios(INSTRUMENT, '1d'), { wrapper })
    await waitFor(() => expect(result.current.data).toHaveLength(1))
    const batcher = createInvalidationBatcher(client)
    batcher.add('scenario')
    batcher.flush()
    await waitFor(() => expect(result.current.data).toHaveLength(scenarios.length))
  })
})

describe('useScenario', () => {
  const s = scenarios[0]!

  it('uses the cached current count as the placeholder while the detail loads', async () => {
    const { client, wrapper } = setup()
    seedScenarioQueries(client, { instrument: INSTRUMENT, tf: '1d', scenarios })
    let release: () => void = () => {}
    const gate = new Promise<void>((r) => (release = r))
    fakeApi({
      [`GET ${scenarioDetailPath(s.scenario_id)}`]: async () => {
        await gate
        return [200, fixtureDetail(s)]
      },
    })
    const { result } = renderHook(() => useScenario(s.scenario_id), { wrapper })
    expect(result.current.isPlaceholderData).toBe(true)
    expect(result.current.data!.scenario.scenario_id).toBe(s.scenario_id)
    expect(result.current.data!.history).toEqual([])
    release()
    await waitFor(() => expect(result.current.isPlaceholderData).toBe(false))
    expect(result.current.data!.history).toHaveLength(6)
  })

  it('does not retry a 404 under the app retry policy', async () => {
    const calls = fakeApi({
      [`GET ${scenarioDetailPath('gone')}`]: [404, { detail: 'Unknown scenario' }],
    })
    const { client, wrapper } = setup()
    client.setDefaultOptions({ queries: { retry: shouldRetry } })
    const { result } = renderHook(() => useScenario('gone'), { wrapper })
    await waitFor(() => expect(result.current.isError).toBe(true))
    expect(calls).toHaveLength(1)
  })

  it('finds a cached count by id', () => {
    const { client } = setup()
    seedScenarioQueries(client, { instrument: INSTRUMENT, tf: '1d', scenarios })
    expect(findCachedScenario(client, scenarios[3]!.scenario_id)?.scenario.rank).toBe(4)
    expect(findCachedScenario(client, 'nope')).toBeUndefined()
    expect(scenarioKeys.detail('x')).toEqual(['scenarios', 'detail', 'x'])
  })
})
