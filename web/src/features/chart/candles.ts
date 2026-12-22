import type { UTCTimestamp } from 'lightweight-charts'

import { api } from '@/lib/api'
import type { Timeframe } from '@/lib/contract'
import type { Candle, CandlePage } from '@/lib/market'

export interface Bar {
  time: UTCTimestamp
  open: number
  high: number
  low: number
  close: number
  volume: number
  /** The feed flagged the bar as a spike (a suspicious wick). */
  spike: boolean
}

export interface CandleChunk {
  /** Oldest first. */
  bars: Bar[]
  hasMore: boolean
  /** The first bar's ts_open exactly as the API sent it: the next page's `end`. */
  oldestTs: string | null
}

export const FIRST_PAGE = 1000
export const OLDER_PAGE = 5000
export const RECENT_LIMIT = 200
export const MAX_LOADED_BARS = 50_000
/** Older history loads when fewer than this many bars lie left of the view. */
export const NEAR_START_BARS = 200

export const TF_SECONDS: Record<Timeframe, number> = {
  '15m': 900,
  '1h': 3600,
  '4h': 14_400,
  '1d': 86_400,
  '1w': 604_800,
}

export function toBar(c: Candle): Bar {
  return {
    time: Math.floor(Date.parse(c.ts_open) / 1000) as UTCTimestamp,
    open: c.o,
    high: c.h,
    low: c.l,
    close: c.c,
    volume: c.v,
    spike: c.is_spike,
  }
}

export interface ChunkRange {
  /** Exclusive: only bars before this ts_open. */
  end?: string | null
  limit: number
}

export async function fetchCandleChunk(
  instrument: string,
  tf: Timeframe,
  { end, limit }: ChunkRange,
  signal?: AbortSignal,
): Promise<CandleChunk> {
  const params = new URLSearchParams({ instrument, tf, limit: String(limit) })
  if (end) params.set('end', end)
  const page = await api<CandlePage>(`/candles?${params}`, { signal })
  return {
    bars: page.candles.map(toBar),
    hasMore: page.has_more,
    oldestTs: page.candles[0]?.ts_open ?? null,
  }
}

/** Pages are newest first (the first page is the latest bars); the result is oldest first. */
export function mergePages(pages: readonly CandleChunk[]): Bar[] {
  const out: Bar[] = []
  for (let p = pages.length - 1; p >= 0; p--) {
    for (const bar of pages[p]!.bars) {
      const last = out[out.length - 1]
      if (last && bar.time <= last.time) continue
      out.push(bar)
    }
  }
  return out
}

/** History with `tail` laid over its end: the tail wins from its first time on. */
export function withTail(history: readonly Bar[], tail: readonly Bar[]): readonly Bar[] {
  const first = tail[0]
  if (!first) return history
  let keep = history.length
  while (keep > 0 && history[keep - 1]!.time >= first.time) keep--
  return [...history.slice(0, keep), ...tail]
}

/** The stored recent bars, then stream bars newer than them: stored bars win for closed bars. */
export function withLiveBars(rest: readonly Bar[], live: readonly Bar[]): Bar[] {
  const out = [...rest]
  const lastTime = out[out.length - 1]?.time ?? -Infinity
  for (const bar of live) if (bar.time > lastTime) out.push(bar)
  return out
}
