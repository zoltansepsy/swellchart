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

/**
 * A market whose feed has never delivered a bar is not listed: there is nothing to show of it.
 * With no market that has one (a new set-up), all are. For lists and pickers only: a market that
 * is switched off has no feed but keeps its history, which gaps and names still need.
 */
export function withData(list: Instrument[]): Instrument[] {
  const listed = list.filter((i) => i.last_bar_close !== null)
  return listed.length === 0 || listed.length === list.length ? list : listed
}

/** The watched instruments in id order, each with its feed status. */
export function useInstruments() {
  return useQuery(instrumentsQuery)
}

/** Those to offer for choosing (`withData`). */
export function useListedInstruments() {
  return useQuery({ ...instrumentsQuery, select: withData })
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
  ETH: 'Ether',
  ETHUSD: 'Ether',
  ETHUSDT: 'Ether',
  MET: 'Micro Ether',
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

/** By key or by symbol. Wave counts, plans, fair value gaps and market mood are Bitcoin's only. */
export const isBitcoin = (key: string): boolean => plainName(key.split('@')[0]!).endsWith('Bitcoin')

type Named = Pick<Instrument, 'symbol' | 'venue' | 'kind'>

/**
 * The name that says which market this is on its own: "Ether, perpetual (Bybit)", "Ether futures
 * (CME)", "S&P 500 futures". Null: Bitcoin and symbols without a plain name go by their symbol.
 */
function ownName({ symbol, venue, kind }: Named): string | null {
  const name = PLAIN_NAMES[symbol]
  // "Micro Bitcoin" is not Bitcoin's own market, so it says what it is.
  if (!name || name === 'Bitcoin') return null
  if (venue !== 'cme') {
    return `${name}, ${kind === 'perp' ? 'perpetual' : kind} (${venueLabel(venue)})`
  }
  // Ether is also traded as spot and perpetual, so its future says where it trades.
  return `${name} futures${name.endsWith('Ether') ? ' (CME)' : ''}`
}

/** The first line of a market's row. */
export const instrumentTitle = (i: Named): string => ownName(i) ?? i.symbol

/** The line under it: "Binance spot", or "ETHUSDT, Binance spot" below a plain name. */
export function instrumentDetail(i: Named): string {
  return ownName(i) === null ? instrumentLabel(i) : `${i.symbol}, ${instrumentLabel(i)}`
}

/** The fewest words that still say which market: "BTCUSDT", "Ether spot", "S&P 500 futures". */
export function shortName(i: Named): string {
  if (ownName(i) === null) return i.symbol
  const kind = i.venue === 'cme' ? 'futures' : i.kind
  return `${PLAIN_NAMES[i.symbol]} ${kind}`
}

/** A market in one line: "BTCUSDT · Binance spot", "Ether, spot (Binance)". */
export function instrumentName(i: Named): string {
  return ownName(i) ?? `${i.symbol} · ${instrumentLabel(i)}`
}

/** The instrument to show: the current one if it is watched, else the default, else the first. */
export function pickInstrument(current: string | null, list: readonly Instrument[]): string | null {
  if (list.length === 0) return current
  if (current !== null && list.some((i) => i.key === current)) return current
  const listed = withData([...list])
  if (listed.some((i) => i.key === DEFAULT_INSTRUMENT)) return DEFAULT_INSTRUMENT
  return listed[0]!.key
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
