/**
 * Server state of the member's Bybit account. The app shell imports this file, so it must import
 * nothing from a directory the bundle test forbids (features/plans, features/chart, …).
 */
import { useMutation, useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'

import {
  disconnectAccount,
  getAccount,
  getFills,
  getPositions,
  putAccountKey,
  type Account,
  type AccountKeyIn,
  type FillPage,
} from '@/lib/account'
import type { Me } from '@/features/auth/me'
import { queryKeys } from '@/lib/queryKeys'

export const accountKeys = {
  status: [...queryKeys.account, 'status'],
  positions: [...queryKeys.account, 'positions'],
  fills: [...queryKeys.account, 'fills'],
} as const

const MINUTE = 60_000
/** A first check normally takes under a minute; after this the page says it takes longer. */
export const SLOW_CHECK_AFTER = 3 * MINUTE

/** How often an open page asks again. Realtime events refresh it sooner. */
export function accountInterval(data: Account | undefined, now: number): number | false {
  const c = data?.connection
  if (!c) return false
  if (c.status !== 'checking') return MINUTE
  return now - Date.parse(c.key_saved_at) < SLOW_CHECK_AFTER ? 3_000 : 15_000
}

const statusQuery = { queryKey: accountKeys.status, queryFn: getAccount, staleTime: 30_000 }

export const useAccount = () =>
  useQuery({
    ...statusQuery,
    refetchInterval: (q) => accountInterval(q.state.data, Date.now()),
  })

/** Whether a Bybit account is connected, for the navigation. False while it is not known. */
export const useAccountConnected = (): boolean =>
  useQuery({ ...statusQuery, select: (a: Account) => a.connection !== null }).data ?? false

export const usePositions = () =>
  useQuery({
    queryKey: accountKeys.positions,
    queryFn: getPositions,
    staleTime: 30_000,
    // The mark price and the result change without an event.
    refetchInterval: MINUTE,
  })

/** The server does not answer, so what is shown is what it said before. */
export const unreachable = (q: { isRefetchError: boolean; fetchStatus: string }): boolean =>
  q.isRefetchError || q.fetchStatus === 'paused'

/**
 * The newest page laid over the fills already held. A stored fill does not change, so the older
 * ones stay without being read again. When the two share none (more than a page of new fills, or
 * another account), only the newest page is kept: there could be a hole between them.
 */
export function mergeFills(held: FillPage | undefined, latest: FillPage): FillPage {
  const fresh = new Set(latest.executions.map((f) => f.exec_id))
  if (latest.next === null || !held?.executions.some((f) => fresh.has(f.exec_id))) return latest
  const reach = Date.parse(latest.executions.at(-1)!.ts)
  const older = held.executions.filter((f) => !fresh.has(f.exec_id) && Date.parse(f.ts) <= reach)
  return { executions: [...latest.executions, ...older], next: held.next }
}

/** The fills: the newest page is read again and again, older ones are added on request. */
export function useFills() {
  const client = useQueryClient()
  return useQuery({
    queryKey: accountKeys.fills,
    queryFn: async () => {
      const latest = await getFills(null)
      // Read after the answer, so older fills added meanwhile are kept.
      return mergeFills(client.getQueryData<FillPage>(accountKeys.fills), latest)
    },
    staleTime: 30_000,
    refetchInterval: MINUTE,
  })
}

/** Not part of the query above, so that a refresh cannot cancel it. */
export function useOlderFills() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (before: string) => getFills(before),
    gcTime: 0,
    onSuccess: (page, before) => {
      client.setQueryData<FillPage>(accountKeys.fills, (held) =>
        held?.next === before
          ? { executions: [...held.executions, ...page.executions], next: page.next }
          : held,
      )
    },
  })
}

/** Who is signed in. An answer that arrives after this changed belongs to someone else. */
const signedIn = (client: QueryClient) => client.getQueryData<Me>(queryKeys.me)?.user_id

async function cacheStatus(client: QueryClient, answer: Account) {
  await client.cancelQueries({ queryKey: accountKeys.status }) // a poll from before the save
  client.setQueryData<Account>(accountKeys.status, answer)
}

/**
 * Not a mutation: TanStack keeps a mutation's variables in its cache, and these hold the secret.
 * The answer holds no part of the key, so it may be cached.
 */
export function useSaveKey() {
  const client = useQueryClient()
  return async (body: AccountKeyIn) => {
    const user = signedIn(client)
    try {
      const answer = await putAccountKey(body)
      if (signedIn(client) === user) await cacheStatus(client, answer)
    } catch (error) {
      // The key may have been stored although its answer was lost: ask.
      void client.invalidateQueries({ queryKey: accountKeys.status })
      throw error
    }
  }
}

export function useDisconnect() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: disconnectAccount,
    gcTime: 0,
    onMutate: () => signedIn(client),
    onSuccess: async (_, __, user) => {
      if (signedIn(client) !== user) return
      await client.cancelQueries({ queryKey: queryKeys.account })
      client.setQueryData<Account>(accountKeys.status, (old) =>
        old ? { ...old, connection: null } : old,
      )
      client.removeQueries({ queryKey: accountKeys.positions })
      client.removeQueries({ queryKey: accountKeys.fills })
    },
  })
}
