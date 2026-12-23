import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, renderHook, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { accountKeys } from '@/features/account/queries'
import { useMatches } from '@/features/matches/queries'
import { connected, notConnected } from '@/test/accountFixtures'
import { fakeApi } from '@/test/fakeApi'
import { match, matchList } from '@/test/matchFixtures'

vi.mock('@/lib/supabase', () => ({
  supabase: { auth: { getSession: async () => ({ data: { session: null } }) } },
}))

afterEach(() => {
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

function setup(account: object, watch = false) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  client.setQueryData(accountKeys.status, account)
  const calls = fakeApi({
    'GET /account': [200, account],
    'GET /matches': [200, matchList([match()])],
  })
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  )
  const view = renderHook(() => useMatches({ watch }), { wrapper })
  const asked = () => calls.filter((c) => c.path === '/matches').length
  return { client, asked, ...view }
}

describe('useMatches', () => {
  it('asks nothing without a connected account', async () => {
    const { result, asked } = setup(notConnected)
    await act(async () => {})
    expect(result.current.data).toBeUndefined()
    expect(asked()).toBe(0)
  })

  it('returns nothing that is cached once the account is disconnected', async () => {
    const { result, client } = setup(connected())
    await waitFor(() => expect(result.current.data?.matches).toHaveLength(1))
    act(() => client.setQueryData(accountKeys.status, notConnected))
    await waitFor(() => expect(result.current.data).toBeUndefined())
  })

  it.each([
    [false, 1],
    [true, 2],
  ])('asks again after a minute only when watched: %s', async (watch, times) => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const { result, asked } = setup(connected(), watch)
    await waitFor(() => expect(result.current.data).toBeDefined())
    await act(() => vi.advanceTimersByTimeAsync(61_000))
    expect(asked()).toBe(times)
  })
})
