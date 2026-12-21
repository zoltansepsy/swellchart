import { formatPct, formatPrice, formatVolume } from '@/lib/format'
import type { Bar } from '@/features/chart/candles'
import { formatBarTime } from '@/features/chart/timeFormat'
import type { StreamStatus } from '@/features/prices/klineSocket'
import type { Timeframe } from '@/lib/contract'

export interface BarReadout {
  open: number
  high: number
  low: number
  close: number
  volume: number
  spike: boolean
  /** Against the previous bar's close; null for the first loaded bar. */
  changePct: number | null
}

export function barReadout(bars: readonly Bar[], index: number): BarReadout | null {
  const bar = bars[index]
  if (!bar) return null
  const prev = bars[index - 1]?.close
  return {
    open: bar.open,
    high: bar.high,
    low: bar.low,
    close: bar.close,
    volume: bar.volume,
    spike: bar.spike,
    changePct: prev ? ((bar.close - prev) / prev) * 100 : null,
  }
}

/** Percent distance from `ref` to `level`: positive when the level is above. */
export function distancePct(level: number, ref: number): number {
  return ((level - ref) / ref) * 100
}

/** The level closest to `ref`, or null. */
export function nearestLevel<T extends { price: number }>(
  levels: readonly T[],
  ref: number,
): T | null {
  let best: T | null = null
  for (const level of levels) {
    if (!best || Math.abs(level.price - ref) < Math.abs(best.price - ref)) best = level
  }
  return best
}

/** The sentence announced when the keyboard moves to a bar. */
export function describeBar(
  bar: Bar,
  prevClose: number | null,
  decimals: number,
  tf: Timeframe,
  timeZone?: string,
): string {
  const p = (v: number) => formatPrice(v, decimals)
  let text = `${formatBarTime(bar.time, tf, timeZone)}: open ${p(bar.open)}, high ${p(bar.high)}, low ${p(bar.low)}, close ${p(bar.close)}`
  if (prevClose) {
    const pct = ((bar.close - prevClose) / prevClose) * 100
    const word = pct > 0 ? 'up' : pct < 0 ? 'down' : 'unchanged'
    text +=
      word === 'unchanged'
        ? ', unchanged'
        : `, ${word} ${formatPct(Math.abs(pct)).replace(/^\+/, '')}`
  }
  text += `, volume ${formatVolume(bar.volume)}`
  if (bar.spike) text += ', flagged as a spike'
  return `${text}.`
}

export type FeedStatusInput = { stream: StreamStatus | 'unavailable'; feedStale: boolean }

/** The word beside the symbol. Never conveyed by colour alone. */
export function streamStatusLabel({ stream, feedStale }: FeedStatusInput): string {
  if (feedStale) return 'Stale'
  switch (stream) {
    case 'live':
      return 'Live'
    case 'connecting':
      return 'Connecting…'
    case 'reconnecting':
      return 'Reconnecting…'
    case 'paused':
      return 'Paused'
    case 'unavailable':
      return 'Closed bars'
  }
}

export const STATUS_TITLE: Record<StreamStatus | 'unavailable', string> = {
  live: 'Live prices from the exchange',
  connecting: 'Connecting to the live price stream',
  reconnecting: 'Reconnecting to the live price stream',
  paused: 'Live prices paused while the tab is hidden',
  unavailable: 'No live stream for this market; updated every minute',
}

export { formatVolume }
