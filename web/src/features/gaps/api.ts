import { keepPreviousData, useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'
import { useSyncExternalStore } from 'react'

import {
  fetchGaps,
  fetchGapStats,
  fetchReconciliation,
  type Gap,
  type GapPage,
  type GapQuery,
  type GapStatsQuery,
} from '@/lib/gaps'
import { queryKeys } from '@/lib/queryKeys'
import { useUi } from '@/stores/ui'

// Imports no chart and no settings code: the command palette reaches this file statically.

function unique<T extends string | number>(values: readonly T[] | undefined): T[] | undefined {
  if (!values || values.length === 0) return undefined
  return [...new Set(values)].sort((a, b) => (a < b ? -1 : a > b ? 1 : 0))
}

/** Defined fields only; arrays sorted, deduped and dropped when empty, so equal filters share a key. */
export function normalizeGapQuery(q: GapQuery): GapQuery {
  const out: GapQuery = {}
  const id = unique(q.id)
  if (id) out.id = id
  const instrument = unique(q.instrument)
  if (instrument) out.instrument = instrument
  const kind = unique(q.kind)
  if (kind) out.kind = kind
  const status = unique(q.status)
  if (status) out.status = status
  const tier = unique(q.tier)
  if (tier) out.tier = tier
  const tf = unique(q.tf)
  if (tf) out.tf = tf
  if (q.hidden !== undefined) out.hidden = q.hidden
  if (q.source !== undefined) out.source = q.source
  if (q.formed_from !== undefined) out.formed_from = q.formed_from
  if (q.formed_to !== undefined) out.formed_to = q.formed_to
  if (q.limit !== undefined) out.limit = q.limit
  if (q.offset !== undefined) out.offset = q.offset
  return out
}

export function normalizeStatsQuery(q: GapStatsQuery): GapStatsQuery {
  const out: GapStatsQuery = {}
  const instrument = unique(q.instrument)
  if (instrument) out.instrument = instrument
  const kind = unique(q.kind)
  if (kind) out.kind = kind
  const tier = unique(q.tier)
  if (tier) out.tier = tier
  const tf = unique(q.tf)
  if (tf) out.tf = tf
  const direction = unique(q.direction)
  if (direction) out.direction = direction
  const bucket = unique(q.size_bucket)
  if (bucket) out.size_bucket = bucket
  if (q.formed_from !== undefined) out.formed_from = q.formed_from
  if (q.formed_to !== undefined) out.formed_to = q.formed_to
  // The order of group_by is the order of the response's keys: kept, only deduped.
  if (q.group_by && q.group_by.length > 0) out.group_by = [...new Set(q.group_by)]
  if (q.curve !== undefined) out.curve = q.curve
  return out
}

export const gapKeys = {
  all: queryKeys.gaps,
  lists: [...queryKeys.gaps, 'list'] as const,
  list: (q: GapQuery) => [...queryKeys.gaps, 'list', normalizeGapQuery(q)] as const,
  one: (id: string) => [...queryKeys.gaps, 'one', id] as const,
  stats: (q: GapStatsQuery) => [...queryKeys.gaps, 'stats', normalizeStatsQuery(q)] as const,
  reconciliation: [...queryKeys.gaps, 'reconciliation'] as const,
}

export function useGapList(
  q: GapQuery,
  opts: { enabled?: boolean; refetchInterval?: number | false } = {},
) {
  return useQuery({
    queryKey: gapKeys.list(q),
    queryFn: () => fetchGaps(normalizeGapQuery(q)),
    staleTime: 30_000,
    placeholderData: keepPreviousData,
    ...opts,
  })
}

export function useGapStats(q: GapStatsQuery, opts: { enabled?: boolean } = {}) {
  return useQuery({
    queryKey: gapKeys.stats(q),
    queryFn: () => fetchGapStats(normalizeStatsQuery(q)),
    staleTime: 60_000,
    placeholderData: keepPreviousData,
    ...opts,
  })
}

export function useReconciliation() {
  return useQuery({
    queryKey: gapKeys.reconciliation,
    queryFn: fetchReconciliation,
    staleTime: 5 * 60_000,
  })
}

/** One gap by id, whatever its age, kind, source or visibility (`gap` events refer to any of them). */
export const lookupQuery = (id: number): GapQuery => ({ id: [id], hidden: 'all', source: 'all' })

export class GapNotFoundError extends Error {
  constructor(id: string) {
    super(`Gap ${id} is not in the ledger`)
  }
}

// One id index per gaps array: cache events must stay cheap.
const indexes = new WeakMap<Gap[], Map<string, Gap>>()

function indexOf(gaps: Gap[]): Map<string, Gap> {
  let index = indexes.get(gaps)
  if (!index) {
    index = new Map(gaps.map((g) => [String(g.id), g]))
    indexes.set(gaps, index)
  }
  return index
}

/**
 * The gap from the most recently updated copy: any cached list (only active ones with
 * `activeOnly`) or its own `one` entry.
 */
export function findCachedGap(
  client: QueryClient,
  id: string,
  activeOnly = false,
): Gap | undefined {
  let best: Gap | undefined
  let bestAt = -1
  for (const query of client.getQueryCache().findAll({ queryKey: gapKeys.lists })) {
    const page = query.state.data as GapPage | undefined
    if (!page || query.state.dataUpdatedAt <= bestAt) continue
    if (activeOnly && query.getObserversCount() === 0) continue
    const found = indexOf(page.gaps).get(id)
    if (found) {
      best = found
      bestAt = query.state.dataUpdatedAt
    }
  }
  if (activeOnly) return best
  const one = client.getQueryState<Gap>(gapKeys.one(id))
  return one?.data && one.dataUpdatedAt > bestAt ? one.data : (best ?? one?.data)
}

/** One gap by id from the API; `GapNotFoundError` when the ledger has none such. */
export async function fetchGap(id: string): Promise<Gap> {
  const n = Number(id)
  if (!Number.isInteger(n)) throw new GapNotFoundError(id)
  const page = await fetchGaps(normalizeGapQuery(lookupQuery(n)))
  const found = page.gaps.find((g) => String(g.id) === id)
  if (!found) throw new GapNotFoundError(id)
  return found
}

export interface GapLookup {
  gap: Gap | undefined
  status: 'pending' | 'error' | 'success' | 'missing'
  error: unknown
  retry: () => void
}

export function useGap(id: string | null): GapLookup {
  const client = useQueryClient()
  const cache = client.getQueryCache()
  const cached = useSyncExternalStore(
    (notify) => cache.subscribe(notify),
    () => (id === null ? undefined : findCachedGap(client, id)),
  )
  // An active list that holds the gap keeps it current; otherwise the lookup stays active, so a
  // `gap` event (which invalidates ['gaps']) refetches it too.
  const held = useSyncExternalStore(
    (notify) => cache.subscribe(notify),
    () => id !== null && findCachedGap(client, id, true) !== undefined,
  )
  const query = useQuery({
    queryKey: gapKeys.one(id ?? ''),
    queryFn: () => fetchGap(id ?? ''),
    enabled: id !== null && !held,
    initialData: cached,
    retry: false,
    staleTime: Infinity,
  })
  const gap = cached ?? query.data
  if (gap) return { gap, status: 'success', error: null, retry: () => {} }
  if (query.isError) {
    return {
      gap: undefined,
      status: query.error instanceof GapNotFoundError ? 'missing' : 'error',
      error: query.error,
      retry: () => void query.refetch(),
    }
  }
  return { gap: undefined, status: 'pending', error: null, retry: () => {} }
}

/** Stores the gap under its own key, so a selection outlives the list's gcTime, then selects it. */
export function selectGap(client: QueryClient, gap: Gap): void {
  client.setQueryData(gapKeys.one(String(gap.id)), gap)
  useUi.getState().select({ kind: 'gap', id: String(gap.id) })
}

/** One week's CME gaps of a market: the reconciliation uses it to select an old matched gap. */
export function prefetchGapWeek(
  client: QueryClient,
  instrument: string,
  from: string,
  to: string,
): Promise<GapPage> {
  const q: GapQuery = {
    instrument: [instrument],
    formed_from: from,
    formed_to: to,
    hidden: 'all',
    kind: ['cme_session', 'maintenance'],
  }
  return client.fetchQuery({
    queryKey: gapKeys.list(q),
    queryFn: () => fetchGaps(normalizeGapQuery(q)),
    staleTime: 30_000,
  })
}
