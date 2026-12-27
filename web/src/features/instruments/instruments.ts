import { queryOptions, useQuery } from '@tanstack/react-query'

import type { HealthChange } from '@/features/live/events'
import { api } from '@/lib/api'
import type { Instrument } from '@/lib/market'
import { queryKeys } from '@/lib/queryKeys'

/** The wave series instrument (settings: wave_series_btc), so the chart and scenarios agree. */
export const DEFAULT_INSTRUMENT = 'BTCUSDT@binance-spot'

/** Also asked for before the app renders (app/earlyData). */
export const instrumentsQuery = queryOptions({
  queryKey: queryKeys.instruments,
  queryFn: () => api<Instrument[]>('/instruments'),
  staleTime: 5 * 60_000,
})

/** The watched instruments in id order, each with its feed status. */
export function useInstruments() {
  return useQuery(instrumentsQuery)
}

const VENUES: Record<string, string> = {
  binance: 'Binance',
  bybit: 'Bybit',
  bitstamp: 'Bitstamp',
  cme: 'CME',
}

export function venueLabel(venue: string): string {
  return VENUES[venue] ?? venue.charAt(0).toUpperCase() + venue.slice(1)
}

const PLAIN_NAMES: Record<string, string> = {
  BTC: 'Bitcoin',
  BTCUSD: 'Bitcoin',
  BTCUSDT: 'Bitcoin',
  MBT: 'Micro Bitcoin',
  ES: 'S&P 500',
  NQ: 'Nasdaq',
  GC: 'Gold',
  CL: 'Oil',
}

/** "ES" is "S&P 500" to someone who does not trade futures; a symbol without a name stays. */
export const plainName = (symbol: string): string => PLAIN_NAMES[symbol] ?? symbol

/** "Binance spot", "CME continuous". */
export function instrumentLabel(i: Pick<Instrument, 'venue' | 'kind'>): string {
  return `${venueLabel(i.venue)} ${i.kind}`
}

/** "BTCUSDT · Binance spot". */
export function instrumentName(i: Pick<Instrument, 'symbol' | 'venue' | 'kind'>): string {
  return `${i.symbol} · ${instrumentLabel(i)}`
}

/** The instrument to show: the current one if it is watched, else the default, else the first. */
export function pickInstrument(current: string | null, list: readonly Instrument[]): string | null {
  if (list.length === 0) return current
  if (current !== null && list.some((i) => i.key === current)) return current
  if (list.some((i) => i.key === DEFAULT_INSTRUMENT)) return DEFAULT_INSTRUMENT
  return list[0]!.key
}

/**
 * "about 8 h" for a market whose data arrives an hour or more late, else null. The field may be
 * missing for some minutes while the API is older than the app.
 */
export function delayText(i: { delay_seconds?: Instrument['delay_seconds'] }): string | null {
  const seconds = i.delay_seconds
  return typeof seconds === 'number' && seconds >= 3600
    ? `about ${Math.round(seconds / 3600)} h`
    : null
}

export function staleInstruments(list: readonly Instrument[] | undefined): Instrument[] {
  return list?.filter((i) => i.feed_status === 'stale') ?? []
}

/** The list with one instrument's feed status replaced; the same array when nothing matches. */
export function applyHealth(list: readonly Instrument[], change: HealthChange): Instrument[] {
  const index = list.findIndex((i) => i.key === change.instrument)
  if (index === -1) return list as Instrument[]
  return list.map((i, n) =>
    n === index ? { ...i, feed_status: change.status, last_bar_close: change.lastBarClose } : i,
  )
}
