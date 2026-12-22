import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, renderHook, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import {
  findCachedGap,
  gapKeys,
  normalizeGapQuery,
  prefetchGapWeek,
  selectGap,
  useGap,
  useGapList,
} from '@/features/gaps/api'
import { createInvalidationBatcher } from '@/features/live/invalidate'
import { gapsPath } from '@/lib/gaps'
import { useUi } from '@/stores/ui'
import { fakeApi } from '@/test/fakeApi'
import { resetStores } from '@/test/fixtures'
import { fixtureGap, gapPage } from '@/test/gapFixtures'

beforeEach(resetStores)
afterEach(() => vi.unstubAllGlobals())

function setup() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false, staleTime: Infinity } },
  })
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  )
  return { client, wrapper }
}

describe('normalizeGapQuery', () => {
  it('sorts, dedupes and drops empty fields', () => {
    const q = normalizeGapQuery({
      instrument: ['ES@x', 'BTC@x', 'ES@x'],
      kind: [],
      status: ['partial', 'open'],
      limit: 10,
    })
    expect(q).toEqual({ instrument: ['BTC@x', 'ES@x'], status: ['open', 'partial'], limit: 10 })
    expect(Object.keys(q)).not.toContain('kind')
  })

  it('gives equal filters equal keys and paths', () => {
    const a = gapKeys.list({ status: ['open', 'partial'], instrument: ['A', 'B'] })
    const b = gapKeys.list({ instrument: ['B', 'A', 'A'], status: ['partial', 'open'] })
    expect(a).toEqual(b)
    expect(gapsPath(normalizeGapQuery({ status: ['partial', 'open'], limit: 5 }))).toBe(
      '/gaps?status=open&status=partial&limit=5',
    )
  })
})

describe('useGapList', () => {
  it('calls the normalised path', async () => {
    const calls = fakeApi({
      'GET /gaps?status=open&status=partial&limit=5': [200, gapPage([fixtureGap()])],
    })
    const { wrapper } = setup()
    const { result } = renderHook(() => useGapList({ limit: 5, status: ['partial', 'open'] }), {
      wrapper,
    })
    await waitFor(() => expect(result.current.data?.gaps).toHaveLength(1))
    expect(calls[0]?.path).toBe('/gaps?status=open&status=partial&limit=5')
  })

  it('refetches after a gap live event', async () => {
    let n = 0
    fakeApi({ 'GET /gaps?limit=5': () => [200, gapPage([fixtureGap({ fill_pct: ++n / 10 })])] })
    const { client, wrapper } = setup()
    const { result } = renderHook(() => useGapList({ limit: 5 }), { wrapper })
    await waitFor(() => expect(result.current.data?.gaps[0]?.fill_pct).toBe(0.1))
    vi.useFakeTimers()
    createInvalidationBatcher(client, 250).add('gap')
    await act(async () => {
      await vi.advanceTimersByTimeAsync(300)
    })
    vi.useRealTimers()
    await waitFor(() => expect(result.current.data?.gaps[0]?.fill_pct).toBe(0.2))
  })
})

describe('useGap', () => {
  it('finds a gap in a cached list without a fetch', () => {
    const calls = fakeApi({})
    const { client, wrapper } = setup()
    client.setQueryData(gapKeys.list({ limit: 5 }), gapPage([fixtureGap({ id: 7 })]))
    const { result } = renderHook(() => useGap('7'), { wrapper })
    expect(result.current.status).toBe('success')
    expect(result.current.gap?.id).toBe(7)
    expect(calls).toHaveLength(0)
  })

  it('looks the gap up by id otherwise', async () => {
    const calls = fakeApi({
      'GET /gaps?id=9&hidden=all&source=all': [200, gapPage([fixtureGap({ id: 9 })])],
    })
    const { wrapper } = setup()
    const { result } = renderHook(() => useGap('9'), { wrapper })
    expect(result.current.status).toBe('pending')
    await waitFor(() => expect(result.current.gap?.id).toBe(9))
    expect(calls).toHaveLength(1)
  })

  it('says missing when the gap is not there', async () => {
    fakeApi({
      'GET /gaps?id=404&hidden=all&source=all': [200, gapPage([])],
    })
    const { wrapper } = setup()
    const { result } = renderHook(() => useGap('404'), { wrapper })
    await waitFor(() => expect(result.current.status).toBe('missing'))
  })

  it('reports an error for a failed lookup', async () => {
    fakeApi({ 'GET /gaps?id=1&hidden=all&source=all': [500, { detail: 'boom' }] })
    const { wrapper } = setup()
    const { result } = renderHook(() => useGap('1'), { wrapper })
    await waitFor(() => expect(result.current.status).toBe('error'))
  })

  it('refetches a gap that only the lookup found when a gap event arrives', async () => {
    let fill = 0.4
    const calls = fakeApi({
      'GET /gaps?id=42&hidden=all&source=all': () => [
        200,
        gapPage([fixtureGap({ id: 42, status: 'partial', fill_pct: fill })]),
      ],
    })
    const { client, wrapper } = setup()
    const { result } = renderHook(() => useGap('42'), { wrapper })
    await waitFor(() => expect(result.current.gap?.fill_pct).toBe(0.4))
    expect(calls).toHaveLength(1)
    fill = 1
    const batcher = createInvalidationBatcher(client, 0)
    batcher.add('gap')
    batcher.flush()
    await waitFor(() => expect(result.current.gap?.fill_pct).toBe(1))
    expect(calls).toHaveLength(2)
  })

  it('does not look a gap up that an active list holds', async () => {
    const calls = fakeApi({})
    const { client, wrapper } = setup()
    client.setQueryData(gapKeys.list({ limit: 5 }), gapPage([fixtureGap({ id: 7 })]))
    const { result } = renderHook(
      () => {
        useGapList({ limit: 5 })
        return useGap('7')
      },
      { wrapper },
    )
    expect(result.current.gap?.id).toBe(7)
    await new Promise((r) => setTimeout(r, 20))
    expect(calls.filter((c) => c.path.includes('id=7'))).toHaveLength(0)
  })

  it('follows the list when a live event refreshes it', async () => {
    const { client, wrapper } = setup()
    client.setQueryData(gapKeys.list({ limit: 5 }), gapPage([fixtureGap({ id: 7, fill_pct: 0.1 })]))
    const { result } = renderHook(() => useGap('7'), { wrapper })
    expect(result.current.gap?.fill_pct).toBe(0.1)
    act(() => {
      client.setQueryData(
        gapKeys.list({ limit: 5 }),
        gapPage([fixtureGap({ id: 7, fill_pct: 0.6 })]),
      )
    })
    expect(result.current.gap?.fill_pct).toBe(0.6)
  })
})

describe('selectGap', () => {
  it('stores the gap under its own key, then selects it', () => {
    const { client } = setup()
    const gap = fixtureGap({ id: 12 })
    selectGap(client, gap)
    expect(client.getQueryData(gapKeys.one('12'))).toBe(gap)
    expect(findCachedGap(client, '12')).toBe(gap)
    expect(useUi.getState().selection).toEqual({ kind: 'gap', id: '12' })
  })
})

describe('prefetchGapWeek', () => {
  it("fetches one week's CME gaps of a market", async () => {
    const calls = fakeApi({
      'GET /gaps?instrument=BTC%40cme-continuous&kind=cme_session&kind=maintenance&hidden=all&formed_from=2018-12-17T00%3A00%3A00Z&formed_to=2018-12-24T00%3A00%3A00Z':
        [200, gapPage([fixtureGap()])],
    })
    const { client } = setup()
    const page = await prefetchGapWeek(
      client,
      'BTC@cme-continuous',
      '2018-12-17T00:00:00Z',
      '2018-12-24T00:00:00Z',
    )
    expect(page.gaps).toHaveLength(1)
    expect(calls).toHaveLength(1)
  })
})
