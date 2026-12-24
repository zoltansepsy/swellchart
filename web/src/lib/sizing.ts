/**
 * POST /sizing: deterministic size, leverage and liquidation (spec: Trade planner → Size,
 * leverage and liquidation). Mirrors backend/src/swellchart/api/sizing.py; change both together.
 * Rates and `*_pct` values are fractions: 0.01 means 1%.
 */
import { api } from '@/lib/api'

export type Side = 'long' | 'short'
/** Why the size is below the one the requested risk gives. */
export type SizingLimit =
  'max_leverage' | 'liquidation_safety' | 'exchange_max_leverage' | 'exchange_risk_limit'
export type SizingWarningCode =
  | 'risk_reduced'
  | 'funding_rate_assumed'
  | 'portfolio_risk'
  | 'account_equity_old'
  | 'account_fee_old'
export interface SizingWarning {
  code: SizingWarningCode
  message: string
}

/** Omitted overrides come from the signed-in user's risk settings. */
export interface SizingRequest {
  side: Side
  entry: number
  stop: number
  equity_usd?: number
  risk_per_trade?: number
  max_leverage?: number
  fee_per_side?: number
  slippage?: number
  /** Per funding interval (8 h on Bybit BTCUSDT). Omitted: Bybit's baseline 0.01%. */
  funding_rate?: number
  /** Omitted: the user's default holding time for funding (3 days). */
  holding_hours?: number
}

export interface SizingResponse {
  instrument: string
  side: Side
  entry: number
  stop: number
  equity_usd: number
  /** Base coin (BTC), a multiple of the lot size. */
  qty: number
  notional_usd: number
  leverage: number
  margin_usd: number
  margin_budget_usd: number
  /** Approximate, isolated margin: not Bybit's own figure. */
  liquidation_price: number
  maintenance_margin_rate: number
  risk_tier: number
  /** Fees and slippage included. */
  risk_usd: number
  risk_pct: number
  requested_risk_pct: number
  fees_usd: number
  funding_rate: number
  funding_interval_hours: number
  holding_hours: number
  /** Positive: the position pays. */
  funding_estimate_usd: number
  limits: SizingLimit[]
  warnings: SizingWarning[]
  // Absent from an older API.
  equity_source?: 'manual' | 'bybit' | 'request'
  equity_read_at?: string | null
  fee_per_side?: number
  fee_source?: 'own' | 'account' | 'default' | 'request'
}

/**
 * The 422 `detail` when sizing refuses a plan. Invalid fields give a list of FastAPI validation
 * errors instead.
 */
export interface SizingRefusal {
  code:
    'invalid_input' | 'stop_wrong_side' | 'liquidation_infeasible' | 'below_min_order' | 'no_equity'
  message: string
}

export function postSizing(request: SizingRequest): Promise<SizingResponse> {
  return api<SizingResponse>('/sizing', { method: 'POST', body: JSON.stringify(request) })
}
