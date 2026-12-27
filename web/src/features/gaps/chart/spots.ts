/** The names of gap and FVG bands, as labels for the layout. Pure. */
import type { Box, Point, SpotLabel } from '@/features/chart/overlays/labels/types'
import type { Band } from '@/features/gaps/chart/model'

const FROM_START = 6
/** How far further left of its start a running band's name may go, in steps of this. */
const STEP_LEFT = 40
const STEPS_LEFT = 4
/** A band that starts this close to the newest candle, or closer, may be named further left. */
const NEW_BAND = 48
/** A name that ends farther than this left of its band gets a line to it. */
const FAR = 24

export interface Where {
  x: (time: number) => number | null
  y: (price: number) => number | null
  /** Pixels a bar. */
  spacing: () => number
  /** Where the newest candle is. */
  newest: () => number | null
  size: () => { width: number; height: number }
}

export interface Naming {
  tone: 'gap-cme' | 'gap-fvg'
  /** Names are left out below this bar spacing, except the selected gap's. */
  minSpacing: number
  selected: string | null
  /** The price the order of the names goes by. */
  price: number | null
  /** Named before all others: the nearest open gap above the price and the one below it. */
  first?: readonly string[]
  /** A phone names a CME gap without its price, which its card gives. */
  phone?: boolean
}

/**
 * The places of a name: at the edge the price has to reach, from the band's start on, inside the
 * band or beyond the edge; else left of the start. Never pinned to the pane's right edge.
 */
function places(band: Band, where: Where, w: number, h: number): Point[] {
  const { width, height } = where.size()
  const x1 = where.x(band.from) ?? 0
  const newest = where.newest()
  const fresh = band.to === null && newest !== null && newest - x1 <= NEW_BAND
  const x2 = band.to === null ? width : (where.x(band.to) ?? width)
  const y = where.y(band.target)
  if (y === null || y < 0 || y > height || x2 < 0 || x1 > width) return []
  const left = Math.max(x1, 0) + FROM_START
  const step = Math.max(0, (Math.min(x2, width) - left - w) / 2)
  // The target is the band's lower edge or its upper one: "inside" is the other way from it.
  const inside = band.target <= band.low ? y - h - 1 : y + 1
  const outside = band.target <= band.low ? y + 1 : y - h - 1
  return [
    ...(step > w ? [0, step, 2 * step] : [0]).flatMap((dx) => [
      { x: left + dx, y: inside },
      { x: left + dx, y: outside },
    ]),
    { x: x1 - w - FROM_START, y: inside },
    // A gap that starts at the newest candles has them left of it: further back there is room.
    ...(fresh
      ? Array.from({ length: STEPS_LEFT }, (_, i) => x1 - w - FROM_START - (i + 1) * STEP_LEFT)
      : []
    ).flatMap((x) => [
      { x, y: inside },
      { x, y: outside },
    ]),
  ]
}

export function gapSpots(bands: readonly Band[], naming: Naming, where: Where): SpotLabel[] {
  const fvg = naming.tone === 'gap-fvg'
  const away = (b: Band) => Math.abs(b.target - (naming.price ?? b.target))
  const later = (b: Band) => Number(!naming.first?.includes(b.id))
  return (
    bands
      // A filled gap is named in its card only, unless it is the one chosen.
      .filter((b) => b.style !== 'filled' || b.id === naming.selected)
      .sort(
        (a, b) =>
          Number(a.style === 'minor') - Number(b.style === 'minor') ||
          later(a) - later(b) ||
          away(a) - away(b),
      )
      .map((band, i) => {
        const chosen = band.id === naming.selected
        const brief = naming.phone === true && band.name !== undefined
        return {
          id: band.id,
          text: brief ? band.shortLabel : band.label,
          short: brief ? band.name : band.shortLabel,
          tone: naming.tone,
          look: fvg && !chosen ? ('faded' as const) : ('plate' as const),
          rank: chosen ? 12 : (fvg ? 16 : 12) + (i + 1) / 1000,
          places: (w: number, h: number) =>
            chosen || where.spacing() >= naming.minSpacing ? places(band, where, w, h) : [],
          leader: (box: Box) => {
            const x = where.x(band.from)
            const y = where.y(band.target)
            return x === null || y === null || box.x + box.w >= x - FAR ? null : { x, y }
          },
        }
      })
  )
}
