/**
 * Server state of the member's Bybit account. The app shell imports this file, so it must import
 * nothing from a directory the bundle test forbids (features/plans, features/chart, …).
 */
import {
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
  type QueryClient,
} from '@tanstack/react-query'

import {
  disconnectAccount,
  getAccount,
  getFills,
  getPositions,
  putAccountKey,
  type Account,
  type AccountKeyIn,
} from '@/lib/account'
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

export const useFills = () =>
  useInfiniteQuery({
    queryKey: accountKeys.fills,
    queryFn: ({ pageParam }) => getFills(pageParam),
    initialPageParam: null as string | null,
    getNextPageParam: (page) => page.next ?? undefined,
    staleTime: 30_000,
  })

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
    await cacheStatus(client, await putAccountKey(body))
  }
}

export function useDisconnect() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: disconnectAccount,
    gcTime: 0,
    onSuccess: async () => {
      await client.cancelQueries({ queryKey: queryKeys.account })
      client.setQueryData<Account>(accountKeys.status, (old) =>
        old ? { ...old, connection: null } : old,
      )
      client.removeQueries({ queryKey: accountKeys.positions })
      client.removeQueries({ queryKey: accountKeys.fills })
    },
  })
}
