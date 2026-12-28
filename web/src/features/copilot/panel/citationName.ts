import { useQuery, useQueryClient } from '@tanstack/react-query'

import { fetchGap, findCachedGap, gapKeys } from '@/features/gaps/api'
import { isBitcoin, plainName } from '@/features/instruments/instruments'
import { findCachedScenario, scenarioKeys, type ScenarioDetail } from '@/features/scenarios/api'
import { api } from '@/lib/api'
import { refLabel, type CopilotRef } from '@/lib/copilot'
import type { Gap } from '@/lib/gaps'

const CANDLES: Record<string, string> = {
  '15m': '15 min',
  '1h': '1 hour',
  '4h': '4 hours',
  '1d': '1 day',
  '1w': '1 week',
}

/** "CME gap 17 Dec (4512)": the day it appeared, and the number the answer uses. */
function gapName(gap: Gap): string {
  const formed = new Date(gap.formed_at)
  const day = formed.toLocaleDateString('en-GB', {
    day: 'numeric',
    month: 'short',
    ...(formed.getFullYear() !== new Date().getFullYear() && { year: 'numeric' }),
  })
  const what = gap.kind === 'fvg' ? 'fair value gap' : 'CME gap'
  const market = isBitcoin(gap.instrument) ? '' : `${plainName(gap.instrument.split('@')[0]!)} `
  const name = `${market}${what} ${day}${gap.tf ? `, ${gap.tf}` : ''} (${gap.id})`
  return name[0]!.toUpperCase() + name.slice(1)
}

/** "Count 1d #123, now ranked 4": the identifier the answer uses, and its place in the ranking. */
function countName(ref: CopilotRef, { scenario }: ScenarioDetail): string {
  const name = `Count ${refLabel(ref)}`
  return scenario.current === false || scenario.rank === null
    ? `${name}, ended`
    : `${name}, now ranked ${scenario.rank}`
}

// A name is read once per cited item. The keys are outside the roots that count and gap events
// refetch, and the realtime reconnect leaves them alone.
const ONCE = {
  staleTime: Infinity,
  gcTime: Infinity,
  retry: false,
  retryOnMount: false,
  refetchOnReconnect: false,
  meta: { refetchOnRealtimeReconnect: false },
} as const

/**
 * The name of what a citation points at, once it is known; until then, and for what cannot be
 * found, undefined. A plan goes by its number, which the plans screen shows too.
 */
export function useCitationName(ref: CopilotRef): string | undefined {
  const { kind, id } = ref
  const client = useQueryClient()
  const gap = useQuery({
    ...ONCE,
    queryKey: ['citation-name', 'gap', id],
    queryFn: () => fetchGap(id),
    initialData: () => (kind === 'gap' ? findCachedGap(client, id) : undefined),
    enabled: kind === 'gap' && /^\d+$/.test(id),
  })
  // A count already on screen or looked at needs no request, and its rank stays current.
  const cached =
    kind === 'scenario'
      ? (findCachedScenario(client, id) ??
        client.getQueryData<ScenarioDetail>(scenarioKeys.detail(id)))
      : undefined
  const count = useQuery({
    ...ONCE,
    queryKey: ['citation-name', 'scenario', id],
    // One snapshot: the history is not needed for a name.
    queryFn: () => api<ScenarioDetail>(`/scenarios/${encodeURIComponent(id)}?history_limit=1`),
    enabled: kind === 'scenario' && !cached,
  })
  if (kind === 'gap') return gap.data && gapName(gap.data)
  const found = cached ?? count.data
  return found && countName(ref, found)
}
