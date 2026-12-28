import type { UTCTimestamp } from 'lightweight-charts'

import { TF_SECONDS } from '@/features/chart/candles'
import {
  DIRECTION_ARROW,
  formatFillPct,
  formatGapDate,
  gapTitle,
  kindShort,
} from '@/features/gaps/format'
import { label } from '@/features/help/terms'
import type { Direction, Timeframe } from '@/lib/contract'
import { formatPct, formatPrice } from '@/lib/format'
import type { Gap, GapStatus } from '@/lib/gaps'
import type { Instrument } from '@/lib/market'

/** 1970-01-05 was a Monday: weekly bars open on Mondays. */
const MONDAY_OFFSET = 345_600

/** The open of the bar that contains `seconds`, on the UTC grid the chart's bars use. */
export function barOpen(seconds: number, tf: Timeframe): UTCTimestamp {
  const step = TF_SECONDS[tf]
  if (tf === '1w') {
    return (Math.floor((seconds - MONDAY_OFFSET) / step) * step + MONDAY_OFFSET) as UTCTimestamp
  }
  return (Math.floor(seconds / step) * step) as UTCTimestamp
}

export type BandStyle = 'open' | 'filled' | 'minor'

export interface Band {
  /** 'gap:<id>' or 'fvg:<id>': the hit-test id. */
  id: string
  gapId: number
  from: UTCTimestamp
  /** null: runs to the right edge. */
  to: UTCTimestamp | null
  low: number
  high: number
  target: number
  fillPct: number
  direction: Direction
  status: GapStatus
  style: BandStyle
  /** Its name on the chart. */
  label: string
  /** The name without the level, for when the full one does not fit. */
  shortLabel: string
  /** "CME gap 26 Dec": the name alone, for a phone without room for how much is filled. */
  name?: string
  approximate: boolean
}

const seconds = (iso: string) => Math.floor(Date.parse(iso) / 1000)

/** "CME gap 17 Dec", "CME daily gap 17 Dec". */
function cmeName(g: Gap, timeZone: string | undefined): string {
  const kind = kindShort(g)
  const date = formatGapDate(g.formed_at, timeZone).replace(/ \d{4}$/, '')
  return `${kind === 'CME' ? label('cme-gap') : `${kind} gap`} ${date}`
}

/** CME gap bands: tracked gaps with a direction and a zone; approximate ones at the spot level. */
export function cmeBands(
  gaps: readonly Gap[],
  o: { tf: Timeframe; approximate: boolean; decimals: number; timeZone?: string },
): Band[] {
  const bands: Band[] = []
  for (const g of gaps) {
    if (!g.tracked || g.direction === null || g.zone_low === null || g.zone_high === null) continue
    let low = g.zone_low
    let high = g.zone_high
    let target = g.fill_target
    if (o.approximate) {
      const s = g.spot_equivalent
      if (!s || s.zone_low === null || s.zone_high === null) continue
      low = s.zone_low
      high = s.zone_high
      target = s.fill_target
    }
    const filled = g.status === 'filled'
    const from = barOpen(seconds(g.formed_at), o.tf)
    bands.push({
      id: `gap:${g.id}`,
      gapId: g.id,
      from,
      to: filled && g.filled_at ? barOpen(seconds(g.filled_at), o.tf) : null,
      low,
      high,
      target,
      fillPct: g.fill_pct,
      direction: g.direction,
      status: g.status,
      style: filled ? 'filled' : g.tier === 'minor' ? 'minor' : 'open',
      // The year is in the card.
      label: `${cmeName(g, o.timeZone)}, ${o.approximate ? '≈' : ''}${formatPrice(target, o.decimals)}, ${formatFillPct(g.fill_pct)} filled`,
      approximate: o.approximate,
      shortLabel: `${cmeName(g, o.timeZone)}, ${formatFillPct(g.fill_pct)} filled`,
      name: cmeName(g, o.timeZone),
    })
  }
  return bands.sort((a, b) => a.from - b.from)
}

/**
 * FVG zones: tracked and still open or partial, from the middle candle of the three. A filled one
 * is drawn only when it is `keep` (the selected gap), to the bar it filled in.
 */
export function fvgBands(
  gaps: readonly Gap[],
  o: { tf: Timeframe; decimals: number; keep?: number | null },
): Band[] {
  const bands: Band[] = []
  for (const g of gaps) {
    if (!g.tracked || g.direction === null || g.zone_low === null || g.zone_high === null) continue
    const filled = g.status === 'filled'
    if (filled && g.id !== o.keep) continue
    bands.push({
      id: `fvg:${g.id}`,
      gapId: g.id,
      from: barOpen(seconds(g.formed_at) - 2 * TF_SECONDS[o.tf], o.tf),
      to: filled && g.filled_at ? barOpen(seconds(g.filled_at), o.tf) : null,
      low: g.zone_low,
      high: g.zone_high,
      target: g.fill_target,
      fillPct: g.fill_pct,
      direction: g.direction,
      status: g.status,
      style: filled ? 'filled' : 'minor',
      label: `${label('fair-value-gap')} ${DIRECTION_ARROW[g.direction]}`,
      shortLabel: `FVG ${DIRECTION_ARROW[g.direction]}`,
      approximate: false,
    })
  }
  return bands.sort((a, b) => a.from - b.from)
}

/** The unfilled band whose target is nearest to the price. */
export function nearestOpen(bands: readonly Band[], price: number): Band | null {
  let best: Band | null = null
  let bestDistance = Infinity
  for (const b of bands) {
    if (b.style === 'filled') continue
    const d = Math.abs(b.target - price)
    if (d < bestDistance) {
      best = b
      bestDistance = d
    }
  }
  return best
}

/** The nearest open gap above the price and the nearest one below it. */
export function nearestEachSide(bands: readonly Band[], price: number): Band[] {
  const open = bands.filter((b) => b.style !== 'minor')
  return [
    nearestOpen(
      open.filter((b) => b.target > price),
      price,
    ),
    nearestOpen(
      open.filter((b) => b.target <= price),
      price,
    ),
  ].filter((b) => b !== null)
}

/** The lines of a hover card. */
export function describeBand(
  b: Band,
  gap: Gap,
  price: number | null,
  decimals: number,
  instruments: readonly Instrument[] = [],
): string[] {
  const lines = [gapTitle(gap, instruments)]
  lines.push(
    `Fill target ${formatPrice(b.target, decimals)}${b.approximate ? ' (approximate spot level)' : ''}`,
  )
  if (gap.kind !== 'fvg' && gap.spot_equivalent && !b.approximate) {
    lines.push(`≈ spot ${formatPrice(gap.spot_equivalent.fill_target, decimals)} (approximate)`)
  }
  const distance =
    price !== null && price !== 0
      ? ` · ${formatPct(((b.target - price) / price) * 100)} from price`
      : ''
  lines.push(`${formatFillPct(b.fillPct)} filled${distance}`)
  lines.push('Click for details')
  return lines
}

/** The screen-reader sentence for the CME gaps on a chart. */
export function gapSummary(
  bands: readonly Band[],
  nearest: Band | null,
  price: number | null,
  decimals: number,
  market: string,
): string | null {
  if (bands.length === 0) return null
  const open = bands.filter((b) => b.style !== 'filled').length
  const filled = bands.length - open
  const symbol = market.split('@')[0]
  let text = `CME gaps on ${symbol}: ${open} open`
  if (nearest) {
    const dist =
      price !== null && price !== 0
        ? `, ${Math.abs(((nearest.target - price) / price) * 100).toFixed(2)}% ${nearest.target >= price ? 'above' : 'below'} the last price`
        : ''
    text += `, nearest ${formatPrice(nearest.target, decimals)}${nearest.approximate ? ' (approximate spot level)' : ''}${dist}`
  }
  text += '.'
  if (filled > 0) text += ` ${filled} filled gaps shown faded.`
  return text
}

export function fvgSummary(bands: readonly Band[], tf: Timeframe): string | null {
  const open = bands.filter((b) => b.style !== 'filled').length
  if (open === 0) return null
  return `Fair value gaps on ${tf}: ${open} open, drawn when zoomed in.`
}
