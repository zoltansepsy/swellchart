import { useEffect, useState } from 'react'

import { streamStatusLabel } from '@/features/chart/readout'
import { delayText } from '@/features/instruments/instruments'
import type { LiveStatus } from '@/features/prices/useLiveCandles'
import { formatClock } from '@/lib/format'
import type { Instrument } from '@/lib/market'
import { useLive } from '@/stores/live'

const GRACE_MS = 10_000

/** `on`, once it has lasted 10 s: what comes and goes sooner does not move the chart. */
export function useLasting(on: boolean): boolean {
  const [lasted, setLasted] = useState(false)
  useEffect(() => {
    if (!on) return undefined
    const timer = setTimeout(() => setLasted(true), GRACE_MS)
    return () => {
      clearTimeout(timer)
      setLasted(false)
    }
  }, [on])
  return on && lasted
}

export interface PriceStatus {
  kind: 'live' | 'closed' | 'waiting' | 'late' | 'stale' | 'reconnecting' | 'replay'
  /** "Binance spot, live", "no new price", "Reconnecting…", "Paused". */
  line: string
  /** Under a price that may be old: "as of 16:52". */
  asOf: string | null
  /** The price stands still: it is greyed. */
  old: boolean
  /** Every trouble, worst first, as the warnings list them. */
  problems: { text: string; detail: string }[]
}

/** The app's own update channel is down. A lost connection counts only after 10 s. */
export function useUpdatesPaused(): boolean {
  return useLasting(useLive((s) => s.disconnectedSince) !== null)
}

export interface PriceInput {
  instrument: Instrument
  market: string
  replay: string | null
  /** The price stream of the chart. */
  stream: LiveStatus
  /** The stream has been reconnecting for a while: then it is a warning, too. */
  reconnectingLong: boolean
  /** When the price stream last sent anything, ms. */
  streamed: number | null
  /** The newest candle's time, ms. */
  candle: number | null
  /** There is a price to show at all. */
  priced: boolean
}

export function priceStatus({
  instrument,
  market,
  replay,
  stream,
  reconnectingLong,
  streamed,
  candle,
  priced,
}: PriceInput): PriceStatus {
  if (replay) return { kind: 'replay', line: replay, asOf: null, old: false, problems: [] }
  const listed = instrument.last_bar_close ? Date.parse(instrument.last_bar_close) : null
  const stored = candle === null && listed === null ? null : Math.max(candle ?? 0, listed ?? 0)
  const clock = (ms: number | null) =>
    ms === null ? null : formatClock(new Date(ms).toISOString())
  const at = clock(streamed ?? stored)
  const delay = delayText(instrument)
  const stale = instrument.feed_status === 'stale'
  // While the stream is live, its messages say nothing about what the app itself last got.
  const since = clock(stream === 'live' ? stored : (streamed ?? stored))
  const problems = [
    ...(stale
      ? [
          {
            text: `No new price${since ? ` since ${since}` : ''}, its alerts are paused`,
            detail:
              'The app gets no prices for this market. Levels and alerts wait for the next one.',
          },
        ]
      : []),
    ...(stream === 'reconnecting' && reconnectingLong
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
  const word = () => streamStatusLabel({ stream, feedStale: false })
  const waiting = stream === 'connecting' || stream === 'paused'
  const [kind, line]: [PriceStatus['kind'], string] = stale
    ? ['stale', 'no new price']
    : stream === 'reconnecting'
      ? ['reconnecting', word()]
      : waiting
        ? ['waiting', word()]
        : delay
          ? ['late', `${market}, ${delay} late`]
          : stream === 'unavailable'
            ? ['closed', word()]
            : // Without a price there is nothing to call live.
              ['live', priced ? `${market}, live` : market]
  return {
    kind,
    line,
    asOf: at && kind !== 'live' && kind !== 'closed' ? `as of ${at}` : null,
    old: kind === 'stale' || kind === 'reconnecting' || kind === 'waiting',
    problems,
  }
}
