import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, renderHook, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import {
  findCachedPlan,
  planKeys,
  useDismissPlan,
  useJournalPlan,
  usePlan,
} from '@/features/plans/api'
import { planListQuery } from '@/features/plans/filters'
import { createInvalidationBatcher } from '@/features/live/invalidate'
import type { PlanList } from '@/lib/plans'
import { fakeApi } from '@/test/fakeApi'
import { fixturePlan, seedPlanQueries } from '@/test/planFixtures'

vi.mock('@/lib/supabase', () => ({
  supabase: { auth: { getSession: async () => ({ data: { session: null } }) } },
}))

afterEach(() => vi.unstubAllGlobals())

function setup(seed?: (c: QueryClient) => void) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  seed?.(client)
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  )
  return { client, wrapper }
}

describe('planKeys', () => {
  it('treats equal filters as one key', () => {
    expect(planKeys.list({ status: ['proposed', 'armed', 'armed'] })).toEqual(
      planKeys.list({ status: ['armed', 'proposed'] }),
    )
    expect(planKeys.list({ status: [] })).toEqual(planKeys.list({}))
  })
})

describe('usePlan', () => {
  it('asks nothing for an id that is not a whole number', () => {
    const calls = fakeApi({})
    const { wrapper } = setup()
    for (const id of ['plan-1', '1.5', '99999999999999999999']) {
      const { result } = renderHook(() => usePlan(id), { wrapper })
      expect(result.current.status).toBe('missing')
    }
    expect(calls).toEqual([])
  })

  it('shows the cached list copy while it reads the plan', () => {
    fakeApi({ 'GET /plans/101': () => new Promise(() => {}) })
    const { wrapper } = setup((c) =>
      c.setQueryData(planKeys.list(planListQuery('open')), {
        plans: [fixturePlan()],
        portfolio: {},
      }),
    )
    const { result } = renderHook(() => usePlan('101'), { wrapper })
    expect(result.current.status).toBe('success')
    expect(result.current.plan?.id).toBe(101)
  })

  it('is missing on a 404, also when a list still holds the plan', async () => {
    fakeApi({ 'GET /plans/101': [404, { detail: 'Plan not found' }] })
    const { wrapper } = setup((c) =>
      c.setQueryData(planKeys.list(planListQuery('open')), {
        plans: [fixturePlan()],
        portfolio: {},
      }),
    )
    const { result } = renderHook(() => usePlan('101'), { wrapper })
    await waitFor(() => expect(result.current.status).toBe('missing'))
  })
})

describe('mutations', () => {
  it('dismisses, patches the caches and refetches the lists', async () => {
    const dismissed = fixturePlan({ status: 'dismissed' })
    const calls = fakeApi({ 'POST /plans/101/dismiss': [200, dismissed] })
    const { client, wrapper } = setup((c) => seedPlanQueries(c))
    const { result } = renderHook(() => useDismissPlan(), { wrapper })
    await act(() => result.current.mutateAsync(101))
    expect(calls).toEqual([{ method: 'POST', path: '/plans/101/dismiss', body: undefined }])
    expect(client.getQueryData(planKeys.one('101'))).toMatchObject({ status: 'dismissed' })
    const open = client.getQueryData<PlanList>(planKeys.list(planListQuery('open')))!
    expect(open.plans.find((p) => p.id === 101)?.status).toBe('dismissed')
    expect(client.getQueryState(planKeys.list(planListQuery('open')))?.isInvalidated).toBe(true)
    expect(findCachedPlan(client, 101)?.status).toBe('dismissed')
  })

  it('posts a journal entry', async () => {
    const calls = fakeApi({
      'POST /plans/101/journal': [200, fixturePlan({ status: 'taken' })],
    })
    const { wrapper } = setup()
    const { result } = renderHook(() => useJournalPlan(), { wrapper })
    const key = 'd1b2c3d4-0000-4000-8000-000000000001'
    await act(() => result.current.mutateAsync({ id: 101, body: { taken: true }, key }))
    expect(calls[0]).toEqual({
      method: 'POST',
      path: `/plans/101/journal?key=${key}`,
      body: { taken: true },
    })
  })

  it('reads the plans again after a 409', async () => {
    fakeApi({ 'POST /plans/101/dismiss': [409, { detail: 'Only a proposed or armed plan' }] })
    const { client, wrapper } = setup((c) => seedPlanQueries(c))
    const { result } = renderHook(() => useDismissPlan(), { wrapper })
    await act(() => result.current.mutateAsync(101).catch(() => {}))
    expect(client.getQueryState(planKeys.one('101'))?.isInvalidated).toBe(true)
  })

  it('is refreshed by a plan event', async () => {
    const { client } = setup((c) => seedPlanQueries(c))
    const batcher = createInvalidationBatcher(client)
    batcher.add('plan')
    batcher.flush()
    expect(client.getQueryState(planKeys.one('101'))?.isInvalidated).toBe(true)
    expect(client.getQueryState(planKeys.list(planListQuery('all')))?.isInvalidated).toBe(true)
  })
})

describe('usePlan polling', () => {
  it('reads the selected plan again every minute, as the lists do', async () => {
    vi.useFakeTimers()
    try {
      const calls = fakeApi({ 'GET /plans/101': [200, fixturePlan()] })
      const { wrapper } = setup()
      renderHook(() => usePlan('101'), { wrapper })
      await act(() => vi.advanceTimersByTimeAsync(100))
      expect(calls).toHaveLength(1)
      await act(() => vi.advanceTimersByTimeAsync(60_000))
      expect(calls).toHaveLength(2)
    } finally {
      vi.useRealTimers()
    }
  })
})

describe('usePlan polling a plan that is not there', () => {
  it('stops, so "not found" does not blink', async () => {
    vi.useFakeTimers()
    try {
      const calls = fakeApi({ 'GET /plans/999': [404, { detail: 'Plan not found' }] })
      const { wrapper } = setup()
      const { result } = renderHook(() => usePlan('999'), { wrapper })
      await act(() => vi.advanceTimersByTimeAsync(100))
      await act(() => vi.advanceTimersByTimeAsync(180_000))
      expect(calls).toHaveLength(1)
      expect(result.current.status).toBe('missing')
    } finally {
      vi.useRealTimers()
    }
  })
})
