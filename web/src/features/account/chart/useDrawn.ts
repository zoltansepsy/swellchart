/** The positions the chart draws, and since when they are old. */
import { useMemo } from 'react'

import {
  unreachable,
  useAccount,
  useChartPositions,
  type ChartPosition,
} from '@/features/account/queries'
import { isOld, readLongAgo, serverNow } from '@/features/account/statusText'
import { useNow } from '@/hooks/useNow'
import type { MarginMode } from '@/lib/account'
import { useUi } from '@/stores/ui'

export interface Drawn {
  positions: ChartPosition[]
  /** When the account was last read, if that is old: nothing else changes with the clock. */
  asOf: string | null
  marginMode: MarginMode | null
}

/**
 * null when there is nothing to draw: the switch is off, no account, never fully read, loading or
 * failed. It never says that there is no position.
 */
export function useDrawnPositions(): Drawn | null {
  const show = useUi((s) => s.showPositions)
  const { data: positions, isRefetchError, fetchStatus } = useChartPositions()
  const account = useAccount()
  const now = useNow(30_000)
  const connection = account.data?.connection
  const lastSync = connection?.last_sync_at ?? null
  const at = serverNow(account.data, account.dataUpdatedAt, now)
  const old =
    !!connection &&
    (isOld(connection, at) ||
      (unreachable({ isRefetchError, fetchStatus }) && readLongAgo(lastSync, at)))
  const asOf = old ? lastSync : null
  const marginMode = connection?.margin_mode ?? null
  const drawn = !!(show && positions && lastSync)
  return useMemo(
    () => (drawn ? { positions: positions!, asOf, marginMode } : null),
    [drawn, positions, asOf, marginMode],
  )
}
