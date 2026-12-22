import { useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'

import { api } from '@/lib/api'
import type { Scenario, Timeframe } from '@/lib/contract'
import { queryKeys } from '@/lib/queryKeys'

/** Mirrors backend/src/swellchart/api/scenarios.py (#20). Change both together. */
export type ScenarioEventType =
  'created' | 'rescored' | 'target_hit' | 'invalidated' | 'completed' | 'superseded'

export interface ScenarioList {
  instrument: string
  scenarios: Scenario[]
}

export interface ScenarioEvent {
  ts: string
  type: ScenarioEventType
  payload: Record<string, unknown>
}

/** A count's place in its tree (ScenarioDetailOut.tree). */
export interface ScenarioTree {
  /** Root first, the parent last. */
  ancestors: Scenario[]
  /** Current children, by timeframe then rank. */
  children: Scenario[]
  /** The best tree through it among current counts; null when it is not current. */
  score: number | null
}

export interface ScenarioDetail {
  scenario: Scenario
  /** Absent from a backend older than #22. */
  tree?: ScenarioTree | null
  /** Snapshots, oldest first. */
  history: Scenario[]
  history_has_more: boolean
  /** Oldest first, the latest 200. */
  events: ScenarioEvent[]
}

/** The counts drawn on the chart and listed first on the Scenarios screen. */
export const SHOWN_COUNTS = 5
export const HISTORY_LIMIT = 100

export const scenarioKeys = {
  current: (instrument: string, tf: Timeframe) =>
    [...queryKeys.scenarios, 'current', instrument, tf] as const,
  detail: (id: string) => [...queryKeys.scenarios, 'detail', id] as const,
}

export const scenarioListPath = (instrument: string, tf: Timeframe) =>
  `/scenarios?${new URLSearchParams({ instrument, tf })}`
export const scenarioDetailPath = (id: string) =>
  `/scenarios/${encodeURIComponent(id)}?history_limit=${HISTORY_LIMIT}`

function byRank(list: ScenarioList): Scenario[] {
  return [...list.scenarios].sort(
    (a, b) =>
      (a.rank ?? Infinity) - (b.rank ?? Infinity) || b.relative_confidence - a.relative_confidence,
  )
}

/** The current stored counts of one timeframe, best first. */
export function useScenarios(
  instrument: string | null,
  tf: Timeframe,
  opts: { enabled?: boolean } = {},
) {
  return useQuery({
    queryKey: scenarioKeys.current(instrument ?? '', tf),
    queryFn: ({ signal }) => api<ScenarioList>(scenarioListPath(instrument!, tf), { signal }),
    enabled: (opts.enabled ?? true) && instrument !== null,
    staleTime: 30_000,
    select: byRank,
  })
}

/** A cached current count by id, used as the placeholder while its detail loads. */
export function findCachedScenario(client: QueryClient, id: string): ScenarioDetail | undefined {
  const lists = client.getQueriesData<ScenarioList>({
    queryKey: [...queryKeys.scenarios, 'current'],
  })
  for (const [, list] of lists) {
    const scenario = list?.scenarios.find((s) => s.scenario_id === id)
    if (scenario) return { scenario, history: [], history_has_more: false, events: [] }
  }
  return undefined
}

/** One count with its snapshot history and events. */
export function useScenario(id: string | null) {
  const client = useQueryClient()
  return useQuery({
    queryKey: scenarioKeys.detail(id ?? ''),
    queryFn: ({ signal }) => api<ScenarioDetail>(scenarioDetailPath(id!), { signal }),
    enabled: id !== null,
    staleTime: 30_000,
    placeholderData: () => (id === null ? undefined : findCachedScenario(client, id)),
  })
}

/**
 * Whether a count is still in the current stored set. A count that dropped out of the top 20
 * writes no snapshot, so an old snapshot's rank is no proof: `current` (#50; true when absent)
 * says so, and as a safety net the id must also be in the current list once that has loaded.
 */
export function useIsCurrent(detail: ScenarioDetail | undefined): boolean {
  const s = detail?.scenario
  const list = useScenarios(s?.instrument ?? null, s?.timeframe ?? '1d')
  if (!s || s.current === false) return false
  return list.data ? list.data.some((c) => c.scenario_id === s.scenario_id) : true
}
