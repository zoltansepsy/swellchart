import { useEffect, useState } from 'react'

import { delayText } from '@/features/instruments/instruments'
import type { LiveStatus } from '@/features/prices/useLiveCandles'
import { formatClock } from '@/lib/format'
import type { Instrument } from '@/lib/market'
import { useLive } from '@/stores/live'

const GRACE_MS = 10_000

export interface PriceStatus {
  /** The worst of the price's troubles, which the price row shows. */
  kind: 'live' | 'late' | 'stale' | 'reconnecting' | 'replay'
  /** "Binance spot, live", "no new price", "Reconnecting…". */
  line: string
  /** Under an old or late price: "as of 16:52". */
  asOf: string | null
  /** Every trouble, worst first, as the warnings list them. */
  problems: { text: string; detail: string }[]
}

/** The app's own update channel is down. A lost connection counts only after 10 s. */
export function useUpdatesPaused(): boolean {
  const since = useLive((s) => s.disconnectedSince)
  const [expiredFor, setExpiredFor] = useState<number | null>(null)
  useEffect(() => {
    if (since === null) return undefined
    const timer = setTimeout(() => setExpiredFor(since), since + GRACE_MS - Date.now())
    return () => clearTimeout(timer)
  }, [since])
  return since !== null && expiredFor === since
}

export interface PriceInput {
  instrument: Instrument
  market: string
  replay: string | null
  /** The price stream of the chart; 'reconnecting' means that the price stands still. */
  stream: LiveStatus | null
  /** When the price shown was last true, ms: the newest candle's. */
  newest: number | null
  /** There is a price to show at all. */
  priced: boolean
}

export function priceStatus({
  instrument,
  market,
  replay,
  stream,
  newest,
  priced,
}: PriceInput): PriceStatus {
  if (replay) return { kind: 'replay', line: replay, asOf: null, problems: [] }
  const at = newest === null ? null : formatClock(new Date(newest).toISOString())
  const asOf = at && `as of ${at}`
  const delay = delayText(instrument)
  const stale = instrument.feed_status === 'stale'
  const reconnecting = stream === 'reconnecting'
  const problems = [
    ...(stale
      ? [
          {
            text: `No new price${at ? ` since ${at}` : ''}, its alerts are paused`,
            detail:
              'The app gets no prices for this market. Levels and alerts wait for the next one.',
          },
        ]
      : []),
    ...(reconnecting
      ? [
          {
            text: 'Prices are reconnecting',
            detail: 'The live price stream broke. The price stands still until it is back.',
          },
        ]
      : []),
    ...(delay
      ? [
          {
            text: `Prices arrive ${delay} late`,
            detail: 'This market’s data is delayed, so the price shown is not the current one.',
          },
        ]
      : []),
  ]
  const line = stale
    ? 'no new price'
    : reconnecting
      ? 'Reconnecting…'
      : delay
        ? `${market}, ${delay} late`
        : // Without a price there is nothing to call live.
          priced
          ? `${market}, live`
          : market
  const kind = stale ? 'stale' : reconnecting ? 'reconnecting' : delay ? 'late' : 'live'
  return { kind, line, asOf: kind === 'live' ? null : asOf, problems }
}
