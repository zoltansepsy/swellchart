/** The positions the chart draws, and since when they are old. */
import { useMemo } from 'react'

import {
  useAccount,
  useChartPositions,
  useChartPositionsReadAt,
  type ChartPosition,
} from '@/features/account/queries'
import { positionOld, serverNow } from '@/features/account/freshness'
import { useNow } from '@/hooks/useNow'
import type { MarginMode } from '@/lib/account'
import { useUi } from '@/stores/ui'

export interface Drawn {
  positions: ChartPosition[]
  /** When the positions were read, if that is old: nothing else changes with the clock. */
  asOf: string | null
  marginMode: MarginMode | null
}

/**
 * null when there is nothing to draw: the switch is off, no account, never fully read, loading or
 * failed. It never says that there is no position.
 */
export function useDrawnPositions(
  /** Also when the layer is off: the phone's own-position row stays. */
  always = false,
): Drawn | null {
  const show = useUi((s) => s.showPositions) || always
  const { data: positions } = useChartPositions()
  const readAt = useChartPositionsReadAt()
  const account = useAccount()
  const now = useNow(30_000)
  const connection = account.data?.connection
  const at = serverNow(account.data, account.dataUpdatedAt, now)
  // By the positions' own read, as the plan card: a request that keeps failing leaves it behind,
  // and a sync that fails elsewhere does not make fresh positions old.
  const asOf = readAt !== null && positionOld(readAt, at) ? readAt : null
  const marginMode = connection?.margin_mode ?? null
  const drawn = !!(show && positions && connection?.last_sync_at)
  return useMemo(
    () => (drawn ? { positions: positions!, asOf, marginMode } : null),
    [drawn, positions, asOf, marginMode],
  )
}
