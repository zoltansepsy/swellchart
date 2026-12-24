import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, renderHook } from '@testing-library/react'
import type { ReactNode } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { accountKeys } from '@/features/account/queries'
import { planKeys } from '@/features/plans/api'
import { planListQuery } from '@/features/plans/filters'
import { useSaveUserSettings } from '@/features/settings/queries'
import { notConnected } from '@/test/accountFixtures'
import { fakeApi } from '@/test/fakeApi'

vi.mock('@/lib/supabase', () => ({
  supabase: { auth: { getSession: async () => ({ data: { session: null } }) } },
}))

afterEach(() => vi.unstubAllGlobals())

describe('useSaveUserSettings', () => {
  it('marks the plans stale: equity and the guard limit are read with them', async () => {
    fakeApi({ 'PUT /settings': [200, {}] })
    const client = new QueryClient()
    const key = planKeys.list(planListQuery('open'))
    client.setQueryData(key, { plans: [] })
    const { result } = renderHook(() => useSaveUserSettings(), {
      wrapper: ({ children }: { children: ReactNode }) => (
        <QueryClientProvider client={client}>{children}</QueryClientProvider>
      ),
    })
    await act(() => result.current.mutateAsync({}))
    expect(client.getQueryState(key)?.isInvalidated).toBe(true)
  })

  it('reads the account status again: it says which equity is in force', async () => {
    fakeApi({ 'PUT /settings': [200, {}] })
    const client = new QueryClient()
    client.setQueryData(accountKeys.status, notConnected)
    const { result } = renderHook(() => useSaveUserSettings(), {
      wrapper: ({ children }: { children: ReactNode }) => (
        <QueryClientProvider client={client}>{children}</QueryClientProvider>
      ),
    })
    await act(() => result.current.mutateAsync({}))
    expect(client.getQueryState(accountKeys.status)?.isInvalidated).toBe(true)
  })
})
