import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, renderHook } from '@testing-library/react'
import type { ReactNode } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { accountKeys } from '@/features/account/queries'
import { planKeys } from '@/features/plans/api'
import { planListQuery } from '@/features/plans/filters'
import {
  settingsKeys,
  useSaveInterfaceSettings,
  useSaveUserSettings,
} from '@/features/settings/queries'
import { storedSeen, storedView, type UserSettings } from '@/lib/settings'
import { notConnected } from '@/test/accountFixtures'
import { fakeApi } from '@/test/fakeApi'
import { userDefaults } from '@/test/settingsFixtures'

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

/** A client with plans and the account loaded, and a wrapper around it. */
function loaded() {
  const client = new QueryClient()
  const plans = planKeys.list(planListQuery('open'))
  client.setQueryData(plans, { plans: [] })
  client.setQueryData(accountKeys.status, notConnected)
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  )
  const stale = () =>
    [plans, accountKeys.status].map((key) => client.getQueryState(key)?.isInvalidated)
  return { client, wrapper, stale }
}

describe('the view and what was seen', () => {
  const saved: UserSettings = {
    ...userDefaults,
    display: { show_minor_gaps: false, view: 'simple', seen: ['tour'] },
  }
  /** What a server without the two settings answers. */
  const older: UserSettings = { ...userDefaults, display: { show_minor_gaps: false } }

  it('save without loading plans or the account again', async () => {
    const calls = fakeApi({ 'PUT /settings': [200, saved] })
    const { client, wrapper, stale } = loaded()
    const { result } = renderHook(() => useSaveInterfaceSettings(), { wrapper })
    await act(() => result.current.mutateAsync({ view: 'simple' }))
    expect(calls.at(-1)?.body).toEqual({ display: { view: 'simple' } })
    expect(client.getQueryData(settingsKeys.mine)).toEqual(saved)
    expect(stale()).toEqual([false, false])
  })

  it('nor does a save of the display settings in the form', async () => {
    fakeApi({ 'PUT /settings': [200, saved] })
    const { wrapper, stale } = loaded()
    const { result } = renderHook(() => useSaveUserSettings(), { wrapper })
    await act(() => result.current.mutateAsync({ display: { view: 'pro' } }))
    expect(stale()).toEqual([false, false])
  })

  it('are not stored by an older server, which refuses them with a 422', async () => {
    fakeApi({ 'PUT /settings': [422, { detail: [{ loc: ['display', 'view'] }] }] })
    const { client, wrapper } = loaded()
    client.setQueryData(settingsKeys.mine, older)
    const { result } = renderHook(() => useSaveInterfaceSettings(), { wrapper })
    await expect(act(() => result.current.mutateAsync({ view: 'pro' }))).resolves.toBeNull()
    expect(client.getQueryData(settingsKeys.mine)).toEqual(older)
  })

  it('wait for each other, so a slow answer never replaces a newer one', async () => {
    const newer = { ...saved, risk: { ...saved.risk, max_leverage: 5 } }
    let answer: () => void = () => {}
    const slow = new Promise<void>((resolve) => (answer = resolve))
    const calls = fakeApi({
      'PUT /settings': async ({ body }) => {
        if (!(body as { display?: unknown }).display) return [200, newer]
        await slow
        return [200, saved]
      },
    })
    const { client, wrapper } = loaded()
    const { result } = renderHook(
      () => ({ interface: useSaveInterfaceSettings(), form: useSaveUserSettings() }),
      { wrapper },
    )
    await act(async () => {
      const first = result.current.interface.mutateAsync({ seen: ['tour'] })
      const second = result.current.form.mutateAsync({ risk: { max_leverage: 5 } })
      await new Promise((resolve) => setTimeout(resolve, 20))
      expect(calls).toHaveLength(1)
      answer()
      await Promise.all([first, second])
    })
    expect(calls).toHaveLength(2)
    expect(client.getQueryData(settingsKeys.mine)).toEqual(newer)
  })

  it('report any other failure', async () => {
    fakeApi({ 'PUT /settings': [503, { detail: 'The database is not reachable.' }] })
    const { wrapper } = loaded()
    const { result } = renderHook(() => useSaveInterfaceSettings(), { wrapper })
    await expect(act(() => result.current.mutateAsync({ seen: ['tour'] }))).rejects.toThrow()
  })

  it('read as not stored when the server does not send them', () => {
    expect([storedView(older), storedSeen(older)]).toEqual([null, []])
    expect([storedView(undefined), storedSeen(undefined)]).toEqual([null, []])
    expect([storedView(saved), storedSeen(saved)]).toEqual(['simple', ['tour']])
  })
})
