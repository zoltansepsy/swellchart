import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
  type QueryClient,
} from '@tanstack/react-query'

import { ApiError } from '@/lib/api'
import {
  dismissPlan,
  fetchPlan,
  fetchPlans,
  postJournal,
  type JournalIn,
  type Plan,
  type PlanList,
  type PlanListQuery,
} from '@/lib/plans'
import { queryKeys } from '@/lib/queryKeys'
import { useUi } from '@/stores/ui'

// Imports no chart code: the inspector and the drawer chunks load this file.

/** Statuses sorted, deduped and dropped when empty, so equal filters share a key. */
export function normalizePlanQuery(q: PlanListQuery): PlanListQuery {
  const out: PlanListQuery = {}
  if (q.status && q.status.length > 0) out.status = [...new Set(q.status)].sort()
  if (q.limit !== undefined) out.limit = q.limit
  return out
}

export const planKeys = {
  all: queryKeys.plans,
  lists: [...queryKeys.plans, 'list'] as const,
  list: (q: PlanListQuery) => [...queryKeys.plans, 'list', normalizePlanQuery(q)] as const,
  one: (id: string) => [...queryKeys.plans, 'one', id] as const,
}

export function usePlanList(
  q: PlanListQuery,
  opts: { enabled?: boolean; refetchInterval?: number | false } = {},
) {
  return useQuery({
    queryKey: planKeys.list(q),
    queryFn: ({ signal }) => fetchPlans(normalizePlanQuery(q), signal),
    staleTime: 30_000,
    placeholderData: keepPreviousData,
    ...opts,
  })
}

/** The plan from the most recently updated cached list that holds it. */
export function findCachedPlan(client: QueryClient, id: number): Plan | undefined {
  let best: Plan | undefined
  let bestAt = -1
  for (const query of client.getQueryCache().findAll({ queryKey: planKeys.lists })) {
    const page = query.state.data as PlanList | undefined
    if (!page || query.state.dataUpdatedAt <= bestAt) continue
    const found = page.plans.find((p) => p.id === id)
    if (found) {
      best = found
      bestAt = query.state.dataUpdatedAt
    }
  }
  return best
}

export interface PlanLookup {
  plan: Plan | undefined
  status: 'pending' | 'error' | 'success' | 'missing'
  error: unknown
  retry: () => void
}

/**
 * One plan by id. An id that is not a whole number, or one the API answers 404 to (another
 * member's plan reads the same as none), is `missing`. It polls like the lists; `fresh` also reads
 * it again at once.
 */
export function usePlan(id: string | null, { fresh = false } = {}): PlanLookup {
  const client = useQueryClient()
  const n = id !== null && /^\d+$/.test(id) && Number.isSafeInteger(Number(id)) ? Number(id) : null
  const query = useQuery({
    queryKey: planKeys.one(id ?? ''),
    queryFn: ({ signal }) => fetchPlan(n!, signal),
    enabled: n !== null,
    staleTime: fresh ? 0 : 30_000,
    refetchInterval: 60_000,
    placeholderData: () => (n === null ? undefined : findCachedPlan(client, n)),
  })
  const retry = () => void query.refetch()
  if (id !== null && n === null) return { plan: undefined, status: 'missing', error: null, retry }
  // A plan that is gone wins over the copy a list still holds.
  if (query.error instanceof ApiError && query.error.status === 404) {
    return { plan: undefined, status: 'missing', error: query.error, retry }
  }
  if (query.data) return { plan: query.data, status: 'success', error: null, retry }
  if (query.isError) return { plan: undefined, status: 'error', error: query.error, retry }
  return { plan: undefined, status: 'pending', error: null, retry }
}

/** Writes the server's answer into the plan's own entry and every cached list, then refetches. */
export function storePlan(client: QueryClient, plan: Plan) {
  client.setQueryData(planKeys.one(String(plan.id)), plan)
  client.setQueriesData<PlanList>(
    { queryKey: planKeys.lists },
    (page) => page && { ...page, plans: page.plans.map((p) => (p.id === plan.id ? plan : p)) },
  )
  // The status filters and the portfolio guard change on the server.
  void client.invalidateQueries({ queryKey: planKeys.lists })
}

/** The plan changed (409) or is gone (404) under the user's feet: read it again. */
function refetchStale(client: QueryClient, error: unknown) {
  if (error instanceof ApiError && (error.status === 409 || error.status === 404)) {
    void client.invalidateQueries({ queryKey: planKeys.all })
  }
}

export function useDismissPlan() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (id: number) => dismissPlan(id),
    onSuccess: (plan) => storePlan(client, plan),
    onError: (error) => refetchStale(client, error),
  })
}

export function useJournalPlan() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: ({ id, body }: { id: number; body: JournalIn }) => postJournal(id, body),
    onSuccess: (plan) => storePlan(client, plan),
    onError: (error) => refetchStale(client, error),
  })
}

export function selectPlan(client: QueryClient, plan: Plan) {
  client.setQueryData(planKeys.one(String(plan.id)), plan)
  useUi.getState().select({ kind: 'plan', id: String(plan.id) })
}
