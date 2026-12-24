import { AlertTriangle } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { Link, useLocation } from 'react-router'

import { useAccount } from '@/features/account/queries'
import { syncOutage } from '@/features/account/statusText'
import { stampText } from '@/features/account/text'
import {
  delayText,
  instrumentName,
  staleInstruments,
  useInstruments,
} from '@/features/instruments/instruments'
import { formatClock } from '@/lib/format'
import { cn } from '@/lib/utils'
import { useLive } from '@/stores/live'

export interface StaleFeed {
  name: string
  lastBarClose: string | null
  /** "about 8 h": how late this market's data is even when all is well. */
  delay?: string | null
}

interface StaleDataBannerProps {
  feeds: StaleFeed[]
  /** Live updates have been down for a while. */
  disconnected: boolean
  /** The Bybit account is not being read; `sizing`: its equity sizes new plans. */
  account?: { readAt: string; sizing: boolean } | null
  timeZone?: string
  className?: string
}

/** Tells the user when data is stale or live updates are paused; nothing otherwise. */
export function StaleDataBanner({
  feeds,
  disconnected,
  account,
  timeZone,
  className,
}: StaleDataBannerProps) {
  if (feeds.length === 0 && !disconnected && !account) return null
  const paused = 'Alerts that depend on it are paused.'
  const lines: string[] = []
  if (feeds.length === 1) {
    const [feed] = feeds
    const since = feed!.lastBarClose
      ? `no new bar since ${formatClock(feed!.lastBarClose, undefined, timeZone)}`
      : 'no new bars'
    const normal = feed!.delay ? `This data normally arrives ${feed!.delay} late. ` : ''
    lines.push(`${feed!.name}: ${since}. ${normal}${paused}`)
  } else if (feeds.length > 1) {
    lines.push(
      `${feeds.length} data feeds are stale: ${feeds.map((f) => f.name).join(', ')}. Alerts that depend on them are paused.`,
    )
  }
  if (disconnected) lines.push('Live updates are paused while the connection is restored.')

  return (
    <div
      role="status"
      className={cn(
        'pointer-events-auto flex items-start gap-2 rounded-lg border border-warning/40 bg-card px-3 py-2 text-sm',
        className,
      )}
    >
      <AlertTriangle className="mt-0.5 size-4 shrink-0 text-warning" aria-hidden />
      <div className="flex flex-col gap-0.5">
        {lines.map((line) => (
          <p key={line}>{line}</p>
        ))}
        {account && (
          <p>
            Bybit account last read {stampText(account.readAt)}. Position alerts pause until it is
            read again.
            {account.sizing && (
              <>
                {' '}
                New plans use the equity from then.{' '}
                <Link to="/account" className="underline underline-offset-4">
                  Bybit account
                </Link>
              </>
            )}
          </p>
        )}
      </div>
    </div>
  )
}

const DISCONNECT_GRACE_MS = 10_000

/**
 * The account's line, when it was read before and is not being read now. Judged at the time of the
 * server's answer, not by the page's clock: a tab that was asleep must not claim an outage. The
 * account screen says it itself.
 */
function useAccountOutage(): StaleDataBannerProps['account'] {
  const { data, dataUpdatedAt } = useAccount()
  const { pathname } = useLocation()
  const connection = data?.connection
  if (!connection || pathname === '/account') return null
  const at = data.as_of ? Date.parse(data.as_of) : dataUpdatedAt
  if (!syncOutage(connection, at)) return null
  return { readAt: connection.last_sync_at!, sizing: data.figures?.equity_source === 'bybit' }
}

/** The banner wired to the instruments list, the connection state and the Bybit account. */
export function ConnectedStaleBanner({ className }: { className?: string }) {
  const account = useAccountOutage()
  const { data } = useInstruments()
  const since = useLive((s) => s.disconnectedSince)
  const feeds = useMemo(
    () =>
      staleInstruments(data).map((i) => ({
        name: instrumentName(i),
        lastBarClose: i.last_bar_close,
        delay: delayText(i),
      })),
    [data],
  )

  // A lost connection counts only after 10 s, so a quick blip does not flash a banner.
  const [expiredFor, setExpiredFor] = useState<number | null>(null)
  useEffect(() => {
    if (since === null) return undefined
    const timer = setTimeout(
      () => setExpiredFor(since),
      Math.max(0, since + DISCONNECT_GRACE_MS - Date.now()),
    )
    return () => clearTimeout(timer)
  }, [since])

  return (
    <StaleDataBanner
      feeds={feeds}
      disconnected={since !== null && expiredFor === since}
      account={account}
      className={className}
    />
  )
}
