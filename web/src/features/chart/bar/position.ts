/** What the member stands to lose, in the words of the phone's position row. Pure. */
import { closedBy, groupExits, result } from '@/features/account/chart/drawing'
import type { ChartPosition } from '@/features/account/queries'
import type { MarginMode } from '@/lib/account'
import { formatPrice } from '@/lib/format'

export interface PositionFacts {
  atRisk: string
  stop: string
  noStop: boolean
  liquidation: string
}

export function positionFacts(
  p: ChartPosition,
  marginMode: MarginMode | null,
  decimals: number,
): PositionFacts {
  const price = (v: number) => formatPrice(v, decimals)
  const stops = groupExits(p, 'stop', decimals)
  const cross = marginMode === 'cross' || marginMode === 'portfolio'
  // Without a stop that closes all of it there is no figure to give.
  let atRisk = 'no fixed limit'
  if (stops.length > 0 && p.stop_covers_all) {
    const closed = closedBy(stops, p.qty)
    const size = closed.reduce((sum, c) => sum + c.closes, 0)
    const at = stops.reduce((sum, s, n) => sum + s.price * closed[n]!.closes, 0) / size
    const made = result(p, size, at)
    // A stop in profit puts nothing at risk; a loss is named without its sign.
    atRisk = made === null ? '—' : made.startsWith('−') ? made.slice(1) : 'nothing'
  }
  const first = stops[0] ? price(stops[0].price) : null
  return {
    atRisk,
    stop: first ? `${first}${p.stop_covers_all ? '' : ' (part)'}` : 'none',
    noStop: stops.length === 0,
    liquidation: p.liq_price === null ? 'not given' : `${cross ? '≈ ' : ''}${price(p.liq_price)}`,
  }
}
