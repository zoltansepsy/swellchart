import { useEffect, useState } from 'react'

import { delayText } from '@/features/instruments/instruments'
import { formatClock } from '@/lib/format'
import type { Instrument } from '@/lib/market'
import { useLive } from '@/stores/live'

const GRACE_MS = 10_000

export interface PriceStatus {
  kind: 'live' | 'late' | 'stale' | 'lost' | 'replay'
  /** "Binance spot, live", "no new price", "connection lost". */
  line: string
  /** Under an old price: "as of 16:52". */
  asOf: string | null
}

/** A lost connection counts only after 10 s, as in the banner. */
function useLost(): boolean {
  const since = useLive((s) => s.disconnectedSince)
  const [expiredFor, setExpiredFor] = useState<number | null>(null)
  useEffect(() => {
    if (since === null) return undefined
    const timer = setTimeout(() => setExpiredFor(since), since + GRACE_MS - Date.now())
    return () => clearTimeout(timer)
  }, [since])
  return since !== null && expiredFor === since
}

export function usePriceStatus(
  instrument: Instrument,
  market: string,
  replay: string | null,
): PriceStatus {
  const lost = useLost()
  const at = instrument.last_bar_close ? formatClock(instrument.last_bar_close) : null
  const asOf = at && `as of ${at}`
  if (replay) return { kind: 'replay', line: replay, asOf: null }
  if (instrument.feed_status === 'stale') return { kind: 'stale', line: 'no new price', asOf }
  if (lost) return { kind: 'lost', line: 'connection lost', asOf }
  const delay = delayText(instrument)
  if (delay) return { kind: 'late', line: `${market}, ${delay} late`, asOf }
  return { kind: 'live', line: `${market}, live`, asOf: null }
}
