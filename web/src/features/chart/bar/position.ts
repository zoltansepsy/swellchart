/** What the member stands to lose, in the words of the phone's position row. Pure. */
import { groupExits } from '@/features/account/chart/drawing'
import type { ChartPosition } from '@/features/account/queries'
import { riskValue } from '@/features/plans/positionRisk'
import type { MarginMode } from '@/lib/account'
import { formatPrice } from '@/lib/format'
import type { PositionRisk } from '@/lib/plans'

export interface PositionFacts {
  atRisk: string
  stopName: string
  stop: string
  noStop: boolean
  liquidation: string
}

/** The server's figure for a position, or why there is none yet. */
export type Risk = PositionRisk | 'loading' | 'failed' | undefined

export function positionFacts(
  p: ChartPosition,
  risk: Risk,
  marginMode: MarginMode | null,
  decimals: number,
): PositionFacts {
  const price = (v: number) => formatPrice(v, decimals)
  const stops = groupExits(p, 'stop', decimals)
  const cross = marginMode === 'cross' || marginMode === 'portfolio'
  const trailingOnly = stops.length === 0 && p.trailing
  const atRisk =
    risk === 'loading'
      ? '…'
      : risk === 'failed'
        ? 'Not loaded'
        : risk
          ? riskValue(risk.risk_usd, risk.basis)
          : 'Not known'
  const first = stops[0] ? price(stops[0].price) : null
  return {
    atRisk,
    stopName: stops.length > 1 ? `${stops.length} stops, first at` : 'Your stop',
    stop: first
      ? `${first}${p.stop_covers_all ? '' : ' (part)'}`
      : trailingOnly
        ? 'Trailing stop'
        : 'none',
    noStop: stops.length === 0,
    liquidation: p.liq_price === null ? 'not given' : `${cross ? '≈ ' : ''}${price(p.liq_price)}`,
  }
}

/**
 * The figure and the position come from two requests: it is old when they are not of the same size,
 * or when it could not be read again.
 */
export const riskOld = (p: ChartPosition, risk: Risk, refreshFailed: boolean): boolean =>
  typeof risk === 'object' && (refreshFailed || risk.qty !== p.qty)
