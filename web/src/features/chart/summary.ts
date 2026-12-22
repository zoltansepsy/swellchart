import { formatPct, formatPrice } from '@/lib/format'
import { formatBarTime } from '@/features/chart/timeFormat'
import type { Timeframe } from '@/lib/contract'

export interface SummaryStats {
  count: number
  firstTime: number
  lastTime: number
  lastClose: number
  prevClose: number | null
  /** Low and high of the last 50 bars. */
  low: number
  high: number
}

export interface SummaryMeta {
  name: string
  tf: Timeframe
  decimals: number
  /** "Prices update live." or "Prices update every minute." */
  liveLabel: string
  /** Intraday times are shown in this zone (default: the browser's), like the readout. */
  timeZone?: string
}

const COUNT = new Intl.NumberFormat('en-US')

/** A text description of the chart for screen readers (spec: UX quality bar). */
export function chartSummary(
  stats: SummaryStats | null,
  meta: SummaryMeta,
  extraLines: readonly string[] = [],
): string {
  if (!stats || stats.count === 0) return `${meta.name}, ${meta.tf} candles. No candles loaded.`
  const { decimals } = meta
  const parts = [
    `${meta.name}, ${meta.tf} candles.`,
    stats.count === 1
      ? `1 bar on ${formatBarTime(stats.firstTime, meta.tf, meta.timeZone)}.`
      : `${COUNT.format(stats.count)} bars from ${formatBarTime(stats.firstTime, meta.tf, meta.timeZone)} to ${formatBarTime(stats.lastTime, meta.tf, meta.timeZone)}.`,
  ]
  let last = `Last price ${formatPrice(stats.lastClose, decimals)}`
  if (stats.prevClose !== null && stats.prevClose !== 0) {
    const pct = ((stats.lastClose - stats.prevClose) / stats.prevClose) * 100
    const word = pct > 0 ? 'up' : pct < 0 ? 'down' : 'unchanged'
    last +=
      word === 'unchanged'
        ? ', unchanged from the previous close.'
        : `, ${word} ${formatPct(Math.abs(pct)).replace(/^\+/, '')} from the previous close.`
  } else last += '.'
  parts.push(last)
  if (stats.count > 1) {
    parts.push(
      `Over the last ${Math.min(stats.count, 50)} bars price ranged from ${formatPrice(stats.low, decimals)} to ${formatPrice(stats.high, decimals)}.`,
    )
  }
  parts.push(meta.liveLabel)
  parts.push(...extraLines)
  parts.push(
    'Use the left and right arrow keys to read bars, Shift with the arrows to scroll, plus and minus to zoom, Home and End for the first and the latest bar.',
  )
  return parts.join(' ')
}
