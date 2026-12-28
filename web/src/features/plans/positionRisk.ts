/** What an open position can lose, in words: one rule for the plan card and the phone's chart. Pure. */
import { formatUsd } from '@/features/plans/format'
import type { MarginMode } from '@/lib/account'
import type { RiskBasis } from '@/lib/plans'

export interface RiskedPosition {
  risk_usd: number | null
  risk_basis: RiskBasis
  stop: number | null
  auto_add_margin: boolean
  liq_price: number | null
}

/** The figure alone, as the server worked it out (fees and slippage in it). */
export function riskValue(usd: number | null, basis: RiskBasis): string {
  if (basis === 'unknown') return 'Not known'
  if (basis === 'unlimited' || usd === null) return 'No fixed limit'
  return basis === 'margin' ? `At least ${formatUsd(usd)}` : formatUsd(usd)
}

/**
 * What the position can lose, and by what that is measured. The plan's figure is left out when plans
 * share the position. Without a limit the note says why: a stop that is missing or does not close all
 * of it, together with what lets the loss go past the position's margin.
 */
export function atRisk(
  p: RiskedPosition,
  planned: string | null,
  margin: MarginMode | null | undefined,
): { value: string; note: string } {
  const stop = p.stop === null ? 'there is no fixed stop' : 'no stop closes all of it'
  if (p.risk_basis === 'unknown') {
    return {
      value: 'Not known',
      note: `${stop}, and Bybit gives no liquidation price or margin to measure by`,
    }
  }
  if (p.risk_basis === 'unlimited' || p.risk_usd === null) {
    const why = p.auto_add_margin
      ? ' and auto-add margin is on'
      : margin === 'cross' || margin === 'portfolio'
        ? ` and the account uses ${margin} margin`
        : ''
    return { value: 'No fixed limit', note: `because ${stop}${why}` }
  }
  const usd = formatUsd(p.risk_usd)
  const plan = planned === null ? '' : `, planned ${planned}`
  switch (p.risk_basis) {
    case 'stop':
      return { value: usd, note: `if the stop is hit${plan}` }
    case 'liquidation':
      return { value: usd, note: `up to the liquidation price${plan}` }
    case 'margin':
      // A lower bound: margin added by hand may be missing from it.
      return {
        value: `At least ${usd}`,
        note: `its margin${p.liq_price === null ? ': Bybit gives no liquidation price' : ''}${plan}`,
      }
  }
}
