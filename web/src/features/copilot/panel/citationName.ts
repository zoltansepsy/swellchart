import { useQuery, useQueryClient } from '@tanstack/react-query'

import { fetchGap, findCachedGap, gapKeys } from '@/features/gaps/api'
import { isBitcoin, plainName } from '@/features/instruments/instruments'
import {
  findCachedScenario,
  scenarioDetailPath,
  scenarioKeys,
  type ScenarioDetail,
} from '@/features/scenarios/api'
import { api } from '@/lib/api'
import type { CopilotRef } from '@/lib/copilot'
import type { Gap } from '@/lib/gaps'

const CANDLES: Record<string, string> = {
  '15m': '15 min',
  '1h': '1 hour',
  '4h': '4 hours',
  '1d': '1 day',
  '1w': '1 week',
}

/** "CME gap 17 Dec", "S&P 500 CME gap 17 Dec 2025": the day it appeared. */
function gapName(gap: Gap): string {
  const formed = new Date(gap.formed_at)
  const day = formed.toLocaleDateString('en-GB', {
    day: 'numeric',
    month: 'short',
    ...(formed.getFullYear() !== new Date().getFullYear() && { year: 'numeric' }),
  })
  const what = gap.kind === 'fvg' ? 'fair value gap' : 'CME gap'
  const market = isBitcoin(gap.instrument) ? '' : `${plainName(gap.instrument.split('@')[0]!)} `
  const name = `${market}${what} ${day}`
  return name[0]!.toUpperCase() + name.slice(1)
}

/** "Main count, 1 day", by its place in the ranking now. */
function countName({ scenario }: ScenarioDetail): string {
  const length = CANDLES[scenario.timeframe] ?? scenario.timeframe
  if (scenario.current === false || scenario.rank === null) return `Earlier count, ${length}`
  return `${scenario.rank === 1 ? 'Main count' : `Count ${scenario.rank}`}, ${length}`
}

/**
 * The name of what a citation points at, once it is known; until then, and for what cannot be
 * found, undefined. A plan goes by its number, which the plans screen shows too.
 */
export function useCitationName({ kind, id }: CopilotRef): string | undefined {
  const client = useQueryClient()
  const gap = useQuery({
    queryKey: gapKeys.one(id),
    queryFn: () => fetchGap(id),
    initialData: () => findCachedGap(client, id),
    enabled: kind === 'gap' && /^\d+$/.test(id),
    staleTime: Infinity,
    retry: false,
  })
  const count = useQuery({
    queryKey: scenarioKeys.detail(id),
    queryFn: () => api<ScenarioDetail>(scenarioDetailPath(id)),
    // A list on screen holds the count already: no request of its own then.
    placeholderData: () => findCachedScenario(client, id),
    enabled: kind === 'scenario' && !findCachedScenario(client, id),
    staleTime: 30_000,
    retry: false,
  })
  if (kind === 'gap') return gap.data && gapName(gap.data)
  if (kind !== 'scenario') return undefined
  const found = count.data ?? findCachedScenario(client, id)
  return found && countName(found)
}
