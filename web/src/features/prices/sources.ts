import type { UTCTimestamp } from 'lightweight-charts'

import type { Bar } from '@/features/chart/candles'
import type { Timeframe } from '@/lib/contract'
import type { Instrument } from '@/lib/market'

export interface LiveKline {
  bar: Bar
  closed: boolean
}

/**
 * A venue's public candle stream: where to connect, what to say after connecting, how to keep the
 * connection alive and how to read a message. Adding a venue means adding one of these.
 */
export interface LiveSource {
  id: string
  url(symbol: string, tf: Timeframe): string
  /** Sent right after the socket opens (venues that subscribe by message). */
  subscribe?(symbol: string, tf: Timeframe): string
  /** Sent while the socket is open (venues that drop idle connections). */
  heartbeat?: { message: string; everyMs: number }
  /** The kline in a message, or null for anything else (acks, pongs, other topics, bad numbers). */
  parse(data: unknown, tf: Timeframe, symbol: string): LiveKline | null
}

function num(value: unknown): number | null {
  const n = typeof value === 'string' || typeof value === 'number' ? Number(value) : NaN
  return Number.isFinite(n) ? n : null
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null
}

function toKline(
  start: unknown,
  o: unknown,
  h: unknown,
  l: unknown,
  c: unknown,
  v: unknown,
  closed: unknown,
): LiveKline | null {
  const values = [num(start), num(o), num(h), num(l), num(c), num(v)]
  if (values.some((x) => x === null) || typeof closed !== 'boolean') return null
  const [t, open, high, low, close, volume] = values as number[]
  return {
    bar: {
      time: (t! / 1000) as UTCTimestamp,
      open: open!,
      high: high!,
      low: low!,
      close: close!,
      volume: volume!,
      spike: false,
    },
    closed,
  }
}

/** Binance's market-data-only host: no key. Interval names equal ours; weeks start Monday UTC. */
export const binanceSpot: LiveSource = {
  id: 'binance-spot',
  url: (symbol, tf) => `wss://data-stream.binance.vision/ws/${symbol.toLowerCase()}@kline_${tf}`,
  parse(data, tf) {
    if (!isRecord(data) || data.e !== 'kline' || !isRecord(data.k)) return null
    const k = data.k
    if (k.i !== tf) return null
    return toKline(k.t, k.o, k.h, k.l, k.c, k.v, k.x)
  },
}

/** Bybit's interval names for the timeframes: minutes as numbers, then D and W. */
export const BYBIT_INTERVAL: Record<Timeframe, string> = {
  '15m': '15',
  '1h': '60',
  '4h': '240',
  '1d': 'D',
  '1w': 'W',
}

/**
 * Bybit v5 public linear (USDT perpetual) stream: no key, one `kline.<interval>.<symbol>` topic
 * per connection, and a ping every 20 s or the server drops the connection. Daily bars open
 * 00:00 UTC and weekly bars Monday 00:00 UTC, like ours (checked against /v5/market/kline).
 */
export const bybitLinear: LiveSource = {
  id: 'bybit-linear',
  url: () => 'wss://stream.bybit.com/v5/public/linear',
  subscribe: (symbol, tf) =>
    JSON.stringify({ op: 'subscribe', args: [`kline.${BYBIT_INTERVAL[tf]}.${symbol}`] }),
  heartbeat: { message: JSON.stringify({ op: 'ping' }), everyMs: 20_000 },
  parse(data, tf, symbol) {
    if (!isRecord(data) || data.topic !== `kline.${BYBIT_INTERVAL[tf]}.${symbol}`) return null
    if (!Array.isArray(data.data)) return null
    // Several updates may share a message; the last is the newest.
    const k: unknown = data.data[data.data.length - 1]
    if (!isRecord(k)) return null
    return toKline(k.start, k.open, k.high, k.low, k.close, k.volume, k.confirm)
  },
}

/** The stream for an instrument, or null: CME and Bitstamp show closed bars only. */
export function liveSourceFor(i: Pick<Instrument, 'venue' | 'kind'>): LiveSource | null {
  if (i.venue === 'binance' && i.kind === 'spot') return binanceSpot
  if (i.venue === 'bybit' && i.kind === 'perp') return bybitLinear
  return null
}
