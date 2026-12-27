import { useMemo } from 'react'

import { useClosedClose } from '@/features/chart/useClosedClose'
import { targetReached } from '@/features/scenarios/plain'
import type { Scenario } from '@/lib/contract'

const NONE: ReadonlySet<number> = new Set()

/**
 * The count's targets that price has been at, by place from 0: by the last closed candle, as the
 * other screens judge it (`targetReached`).
 */
export function useReachedTargets(s: Scenario | null): ReadonlySet<number> {
  const last = useClosedClose()
  const key = s
    ? s.targets.flatMap((t, i) => (targetReached(s, t.zone, last) ? [i] : [])).join()
    : ''
  return useMemo(() => (key ? new Set(key.split(',').map(Number)) : NONE), [key])
}
