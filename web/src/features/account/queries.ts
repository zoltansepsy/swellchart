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
  type Position,
  type PositionExit,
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

/**
 * Nothing is synced: what is held of positions, fills and matches is from another account (a new key of
 * another Bybit user clears the last sync) and must not come back as this one's.
 */
function forgetUnsynced(client: QueryClient, answer: Account): Account {
  if (!answer.connection?.last_sync_at) {
    client.removeQueries({ queryKey: accountKeys.positions })
    client.removeQueries({ queryKey: accountKeys.fills })
    // Matches can be there before the first sync ends, so they go only with a new key. Reset, so
    // that a mounted bell hears of it.
    const before = client.getQueryData<Account>(accountKeys.status)
    if (before && before.connection?.key_saved_at !== answer.connection?.key_saved_at) {
      void client.resetQueries({ queryKey: queryKeys.matches })
    }
  }
  return answer
}

const statusQuery = {
  queryKey: accountKeys.status,
  queryFn: async ({ client }: { client: QueryClient }) =>
    forgetUnsynced(client, await getAccount()),
  staleTime: 30_000,
  // A tab that comes back must not call figures old for up to a minute.
  refetchOnWindowFocus: true,
}

export const useAccount = () =>
  useQuery({
    ...statusQuery,
    refetchInterval: (q) => accountInterval(q.state.data, Date.now()),
  })

/** Whether a Bybit account is connected, for the navigation. False while it is not known. */
export const useAccountConnected = (): boolean =>
  useQuery({ ...statusQuery, select: (a: Account) => a.connection !== null }).data ?? false

const positionsQuery = {
  queryKey: accountKeys.positions,
  queryFn: getPositions,
  staleTime: 30_000,
  refetchOnWindowFocus: true,
  // The mark price and the result change without an event.
  refetchInterval: MINUTE,
}

export const usePositions = () => useQuery(positionsQuery)

/** What the chart draws of a position: nothing that changes with the price. */
export interface ChartPosition {
  symbol: string
  instrument: string
  position_idx: number
  side: Position['side']
  qty: number
  entry_price: number
  liq_price: number | null
  settle_coin: string
  trailing: boolean
  stop_covers_all: boolean
  exits: { kind: PositionExit['kind']; price: number; qty: number | null }[]
}

/** Module level, so that TanStack sees one function and keeps the old value when nothing moved. */
export function toChartPositions({ positions }: { positions: Position[] }): ChartPosition[] {
  return positions.flatMap((p) =>
    p.instrument === null
      ? []
      : [
          {
            symbol: p.symbol,
            instrument: p.instrument,
            position_idx: p.position_idx,
            side: p.side,
            qty: p.qty,
            entry_price: p.entry_price,
            liq_price: p.liq_price,
            settle_coin: p.settle_coin,
            trailing: p.trailing_stop !== null,
            stop_covers_all: p.stop_covers_all,
            exits: p.exits.map(({ kind, price, qty }) => ({ kind, price, qty })),
          },
        ],
  )
}

/** When the oldest of the drawn positions was read; null without any. */
export const oldestRead = ({ positions }: { positions: Position[] }): string | null =>
  positions.reduce<string | null>(
    (oldest, p) =>
      p.instrument !== null && (oldest === null || Date.parse(p.read_at) < Date.parse(oldest))
        ? p.read_at
        : oldest,
    null,
  )

/** Apart from the positions, so that a new read alone redraws nothing while it is fresh. */
export function useChartPositionsReadAt(): string | null {
  const connected = useAccountConnected()
  const { data } = useQuery({ ...positionsQuery, select: oldestRead, enabled: connected })
  return connected ? (data ?? null) : null
}

export function useChartPositions() {
  const connected = useAccountConnected()
  const query = useQuery({ ...positionsQuery, select: toChartPositions, enabled: connected })
  // Held positions of an account that was disconnected are not this one's.
  return { ...query, data: connected ? query.data : undefined }
}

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
export const signedIn = (client: QueryClient) => client.getQueryData<Me>(queryKeys.me)?.user_id

async function cacheStatus(client: QueryClient, answer: Account) {
  await client.cancelQueries({ queryKey: accountKeys.status }) // a poll from before the save
  client.setQueryData<Account>(accountKeys.status, forgetUnsynced(client, answer))
}

/** Waits before asking for the status again, when the server cannot be asked either. */
const ASK_AGAIN_AFTER = [2_000, 5_000, 10_000]

/**
 * After a save that seems to have failed: whether the key was stored all the same (its answer can
 * get lost). `savedAt` is `key_saved_at` from before the save.
 */
async function wasStored(client: QueryClient, user: string | undefined, savedAt?: string) {
  for (const wait of [0, ...ASK_AGAIN_AFTER]) {
    if (wait) await new Promise((resolve) => setTimeout(resolve, wait))
    let answer: Account
    try {
      answer = await getAccount()
    } catch {
      continue
    }
    if (signedIn(client) !== user) return false
    await cacheStatus(client, answer)
    return answer.connection !== null && answer.connection.key_saved_at !== savedAt
  }
  return false
}

/**
 * Not a mutation: TanStack keeps a mutation's variables in its cache, and these hold the secret.
 * The answer holds no part of the key, so it may be cached.
 */
export function useSaveKey() {
  const client = useQueryClient()
  return async (body: AccountKeyIn) => {
    const user = signedIn(client)
    const savedAt = client.getQueryData<Account>(accountKeys.status)?.connection?.key_saved_at
    try {
      const answer = await putAccountKey(body)
      if (signedIn(client) === user) await cacheStatus(client, answer)
    } catch (error) {
      if (!(await wasStored(client, user, savedAt))) throw error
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
      // The fills are deleted with the account, so no trade can be confirmed any more, and the
      // plans lose what was worked out from it.
      client.removeQueries({ queryKey: queryKeys.matches })
      void client.invalidateQueries({ queryKey: queryKeys.plans })
      // The equity and fee in force are no longer the account's.
      void client.invalidateQueries({ queryKey: accountKeys.status })
    },
  })
}
