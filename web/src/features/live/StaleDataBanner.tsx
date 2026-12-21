import { AlertTriangle } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'

import {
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
}

interface StaleDataBannerProps {
  feeds: StaleFeed[]
  /** Live updates have been down for a while. */
  disconnected: boolean
  timeZone?: string
  className?: string
}

/** Tells the user when data is stale or live updates are paused; nothing otherwise. */
export function StaleDataBanner({
  feeds,
  disconnected,
  timeZone,
  className,
}: StaleDataBannerProps) {
  if (feeds.length === 0 && !disconnected) return null
  const paused = 'Alerts that depend on it are paused.'
  const lines: string[] = []
  if (feeds.length === 1) {
    const [feed] = feeds
    const since = feed!.lastBarClose
      ? `no new bar since ${formatClock(feed!.lastBarClose, new Date(), timeZone)}`
      : 'no new bars'
    lines.push(`${feed!.name}: ${since}. ${paused}`)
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
      </div>
    </div>
  )
}

const DISCONNECT_GRACE_MS = 10_000

/** The banner wired to the instruments list and the connection state. */
export function ConnectedStaleBanner({ className }: { className?: string }) {
  const { data } = useInstruments()
  const since = useLive((s) => s.disconnectedSince)
  const feeds = useMemo(
    () =>
      staleInstruments(data).map((i) => ({
        name: instrumentName(i),
        lastBarClose: i.last_bar_close,
      })),
    [data],
  )

  // Disconnected counts only after 10 s, so a quick blip does not flash a banner.
  const [graceOver, setGraceOver] = useState(false)
  useEffect(() => {
    if (since === null) {
      setGraceOver(false)
      return undefined
    }
    const remaining = since + DISCONNECT_GRACE_MS - Date.now()
    if (remaining <= 0) {
      setGraceOver(true)
      return undefined
    }
    setGraceOver(false)
    const timer = setTimeout(() => setGraceOver(true), remaining)
    return () => clearTimeout(timer)
  }, [since])

  return (
    <StaleDataBanner
      feeds={feeds}
      disconnected={since !== null && graceOver}
      className={className}
    />
  )
}
