import { useLocation } from 'react-router'

import { syncOutage } from '@/features/account/freshness'
import { useAccount } from '@/features/account/queries'

/**
 * The account's line, when it was read before and is not being read now. Judged at the time of the
 * server's answer, not by the page's clock: a tab that was asleep must not claim an outage. The
 * account screen says it itself.
 */
export function useAccountOutage(): { readAt: string; sizing: boolean } | null {
  const { data, dataUpdatedAt } = useAccount()
  const { pathname } = useLocation()
  const connection = data?.connection
  if (!connection || pathname === '/account') return null
  const at = data.as_of ? Date.parse(data.as_of) : dataUpdatedAt
  if (!syncOutage(connection, at)) return null
  return { readAt: connection.last_sync_at!, sizing: data.figures?.equity_source === 'bybit' }
}
