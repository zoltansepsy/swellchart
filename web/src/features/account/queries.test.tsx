import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, renderHook, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { queryKeys } from '@/lib/queryKeys'
import { ago, connected, fill, firstCheck, notConnected } from '@/test/accountFixtures'
import { fakeApi, type FakeResponse } from '@/test/fakeApi'
import { member } from '@/test/fixtures'
import {
  accountInterval,
  accountKeys,
  mergeFills,
  useDisconnect,
  useFills,
  useAccount,
  useOlderFills,
  useSaveKey,
} from './queries'

afterEach(() => vi.unstubAllGlobals())

function hook<T>(use: () => T) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  client.setQueryData(queryKeys.me, member)
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  )
  return { client, ...renderHook(use, { wrapper }) }
}

/** A request that is answered when the test says so. */
function held(path: string) {
  let answer: (r: FakeResponse) => void = () => {}
  const calls = fakeApi({
    [path]: () => new Promise<FakeResponse>((resolve) => (answer = resolve)),
  })
  return { calls, answer: (r: FakeResponse) => answer(r) }
}

const HOUR = 3_600_000

describe('an answer that arrives after the user has changed', () => {
  it('to a save is dropped', async () => {
    const server = held('PUT /account/key')
    const { client, result } = hook(useSaveKey)
    const saved = result.current({ api_key: 'k', api_secret: 's', label: null })
    await waitFor(() => expect(server.calls).toHaveLength(1))
    client.clear() // what signing out does
    server.answer([202, firstCheck()])
    await saved
    expect(client.getQueryData(accountKeys.status)).toBeUndefined()
  })

  it('to a disconnect leaves the next user alone', async () => {
    const server = held('DELETE /account')
    const { client, result } = hook(useDisconnect)
    act(() => result.current.mutate())
    await waitFor(() => expect(server.calls).toHaveLength(1))
    client.clear()
    client.setQueryData(queryKeys.me, { ...member, user_id: 'someone-else' })
    client.setQueryData(accountKeys.status, connected())
    server.answer([204])
    await waitFor(() => expect(client.isMutating()).toBe(0))
    expect(client.getQueryData(accountKeys.status)).toMatchObject({ connection: {} })
  })
})

describe('a disconnect', () => {
  it('drops the matches and reads the plans again', async () => {
    fakeApi({ 'DELETE /account': [204] })
    const { client, result } = hook(useDisconnect)
    client.setQueryData(accountKeys.status, connected())
    client.setQueryData([...queryKeys.matches, 'list'], { matches: [] })
    client.setQueryData([...queryKeys.plans, 'one', '1'], { id: 1 })
    await act(() => result.current.mutateAsync())
    expect(client.getQueryData([...queryKeys.matches, 'list'])).toBeUndefined()
    expect(client.getQueryState([...queryKeys.plans, 'one', '1'])?.isInvalidated).toBe(true)
  })
})

const page = (ids: number[], next: string | null) => ({
  executions: ids.map((i) => fill({ exec_id: `e-${i}`, ts: ago((100 - i) * 60_000) })),
  next,
})
const ids = (p: { executions: { exec_id: string }[] }) => p.executions.map((f) => f.exec_id)

describe('mergeFills', () => {
  it('adds the new ones and keeps the older ones with their cursor', () => {
    const merged = mergeFills(page([3, 2, 1], 'c1'), page([4, 3], 'c3'))
    expect(ids(merged)).toEqual(['e-4', 'e-3', 'e-2', 'e-1'])
    expect(merged.next).toBe('c1')
  })

  it('takes the newest page alone when there could be a hole, or nothing more', () => {
    expect(ids(mergeFills(page([2, 1], 'c1'), page([9, 8], 'c8')))).toEqual(['e-9', 'e-8'])
    expect(ids(mergeFills(page([2, 1], null), page([2], null)))).toEqual(['e-2'])
    expect(ids(mergeFills(undefined, page([2], 'c2')))).toEqual(['e-2'])
  })
})

describe('fills', () => {
  it('a refresh reads one page and does not cancel the older ones', async () => {
    let older: (r: FakeResponse) => void = () => {}
    const calls = fakeApi({
      'GET /executions?limit=50': [200, page([4, 3], 'c3')],
      'GET /executions?limit=50&before=c2': () =>
        new Promise<FakeResponse>((resolve) => (older = resolve)),
    })
    const { client, result } = hook(() => ({ fills: useFills(), older: useOlderFills() }))
    await waitFor(() => expect(result.current.fills.data).toBeDefined())
    act(() => void client.setQueryData(accountKeys.fills, page([3, 2], 'c2')))
    act(() => result.current.older.mutate('c2'))
    await waitFor(() => expect(calls).toHaveLength(2))
    // What an account event does.
    await act(() => client.invalidateQueries({ queryKey: queryKeys.account }))
    older([200, page([1], null)])
    await waitFor(() =>
      expect(ids(result.current.fills.data!)).toEqual(['e-4', 'e-3', 'e-2', 'e-1']),
    )
    expect(calls).toHaveLength(3)
  })
})

describe('accountInterval', () => {
  it('asks nothing without an account', () => {
    expect(accountInterval(undefined, Date.now())).toBe(false)
    expect(accountInterval(notConnected, Date.now())).toBe(false)
  })

  it('asks often while a new key is checked, then less often', () => {
    expect(accountInterval(firstCheck(), Date.now())).toBe(3_000)
    expect(accountInterval(firstCheck({ key_saved_at: ago(180_000) }), Date.now())).toBe(15_000)
  })

  it.each(['ok', 'failing', 'blocked', 'stopped'] as const)(
    'asks every minute when %s',
    (status) => {
      expect(accountInterval(connected({ status }), Date.now())).toBe(60_000)
    },
  )
})

describe('a status without a full sync', () => {
  it("drops the positions, fills and matches held: they may be another account's", async () => {
    fakeApi({ 'GET /account': [200, firstCheck()] })
    const { client, result } = hook(() => useAccount())
    client.setQueryData(accountKeys.positions, { positions: [] })
    client.setQueryData(accountKeys.fills, page([1], null))
    client.setQueryData(queryKeys.matches, { matches: [{}], none: [] })
    // The same key: a match can be there before its first sync ends.
    await act(() => result.current.refetch())
    expect(client.getQueryData(queryKeys.matches)).toBeDefined()
    client.setQueryData(accountKeys.status, connected({ key_saved_at: ago(HOUR) }))
    await act(() => result.current.refetch())
    expect(client.getQueryData(accountKeys.positions)).toBeUndefined()
    expect(client.getQueryData(accountKeys.fills)).toBeUndefined()
    expect(client.getQueryData(queryKeys.matches)).toBeUndefined()
  })
})
