import type { PlanListQuery, PlanStatus } from '@/lib/plans'

export type PlanFilter = 'open' | 'taken' | 'closed' | 'expired' | 'dismissed' | 'all'

export const PLAN_FILTERS: readonly {
  value: PlanFilter
  label: string
  statuses?: PlanStatus[]
}[] = [
  { value: 'open', label: 'Open', statuses: ['proposed', 'armed'] },
  { value: 'taken', label: 'Taken', statuses: ['taken'] },
  { value: 'closed', label: 'Closed', statuses: ['closed'] },
  { value: 'expired', label: 'Expired', statuses: ['expired'] },
  { value: 'dismissed', label: 'Dismissed', statuses: ['dismissed'] },
  { value: 'all', label: 'All' },
]

export const PLAN_LIST_LIMIT = 100

/** A plan that has not ended: warnings about what may still happen to it are shown. */
export const notEnded = (status: PlanStatus) =>
  status === 'proposed' || status === 'armed' || status === 'taken'

export function filterDef(filter: PlanFilter) {
  return PLAN_FILTERS.find((f) => f.value === filter)!
}

export function planListQuery(filter: PlanFilter): PlanListQuery {
  const { statuses } = filterDef(filter)
  return statuses
    ? { status: [...statuses].sort(), limit: PLAN_LIST_LIMIT }
    : { limit: PLAN_LIST_LIMIT }
}

export function parseFilter(raw: string | null): PlanFilter {
  return PLAN_FILTERS.find((f) => f.value === raw)?.value ?? 'open'
}

export function inFilter(filter: PlanFilter, status: PlanStatus): boolean {
  const { statuses } = filterDef(filter)
  return !statuses || statuses.includes(status)
}
