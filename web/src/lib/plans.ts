/**
 * Trade plans (GET /plans, /plans/{id}, POST /plans/{id}/dismiss and /journal; spec: Trade
 * planner). Mirrors backend/src/swellchart/api/plans.py; change both together. `*_pct` values and
 * rates are fractions: 0.01 means 1%. Times are ISO strings. The perpetual's prices are the ones
 * traded; `spot` is the analysed series' approximate equivalent.
 *
 * The notification tray reads this file, so it imports nothing from features/.
 */
import { api } from '@/lib/api'
import type { CalibratedLikelihood, Degree, Direction, Pattern, Timeframe } from '@/lib/contract'
import type { Side, SizingLimit } from '@/lib/sizing'

export type PlanStatus = 'proposed' | 'armed' | 'taken' | 'dismissed' | 'expired' | 'closed'
export type SetupType = 'wave_3' | 'wave_5' | 'wave_c' | 'end_of_correction' | 'triangle_thrust'
export type EntryKind = 'limit' | 'stop'

export interface PricePair {
  perp: number
  spot: number
}

export interface LinePoint {
  /** The open of the bar (for B and D, the pivot's bar). */
  at: string
  price: PricePair
}

/** A moving entry: the triangle's B–D line it follows. */
export interface EntryLine {
  b: LinePoint
  d: LinePoint
  /** The open of the bar `entry.price` is for. */
  at: string
  /** The entry per bar, from the plan's first to its last. */
  levels: LinePoint[]
}

export interface PlanEntry {
  kind: EntryKind
  price: PricePair
  zone: [PricePair, PricePair] | null
  rule: string
  /** Null or absent: a fixed entry (the web can be deployed before the API). */
  line?: EntryLine | null
}

export interface PlanStop {
  price: PricePair
  invalidation: PricePair
  /** Why the invalidation is where it is. */
  rule: string
}

export interface PlanTarget {
  zone: [number, number]
  zone_spot: [number, number]
  basis: string[]
  strength: number
  confluence: string[]
  reward_to_risk: number
}

export interface PlanSizing {
  qty: number
  notional_usd: number
  leverage: number
  margin_usd: number
  margin_budget_usd: number
  liquidation_price: number
  maintenance_margin_rate: number
  risk_tier: number
  risk_usd: number
  risk_pct: number
  requested_risk_pct: number
  equity_usd: number
  fees_usd: number
  funding_rate: number
  funding_interval_hours: number
  holding_hours: number
  /** Positive: the position pays. */
  funding_estimate_usd: number
  limits: SizingLimit[]
}

export interface PlanWarning {
  code: string
  message: string
}

export interface PlanScenario {
  scenario_id: string
  as_of: string
  timeframe: Timeframe
  degree: Degree
  pattern: Pattern
  direction: Direction
  position: string
  rank: number | null
  relative_confidence: number
  /** Measured on closed plans, while a calibration is valid for this one. */
  calibrated?: CalibratedLikelihood | null
}

export interface Journal {
  id: number
  taken: boolean
  fill_price: number | null
  exit_price: number | null
  notes: string | null
  created_at: string
  /** Written by a match of Bybit fills. Absent from an older API. */
  from_fills?: boolean
}

/** What the position's risk is measured to; `margin`: at least that much. */
export type RiskBasis = 'stop' | 'liquidation' | 'margin' | 'unlimited' | 'unknown'

/** The member's open position on a taken plan's instrument and side. */
export interface PlanPosition {
  symbol: string
  position_idx: number
  side: Side
  qty: number
  entry_price: number
  stop: number | null
  stop_covers_all: boolean
  /** From the plan's stop. */
  stop_differs: 'closer' | 'further' | null
  liq_price: number | null
  auto_add_margin: boolean
  /** What it can lose; null: no fixed limit. */
  risk_usd: number | null
  risk_basis: RiskBasis
  read_at: string
  old: boolean
  /** The other taken plans on the same position. Absent from an older API. */
  shared_with?: number[]
}

export interface PositionRisk {
  symbol: string
  instrument: string | null
  position_idx: number
  side: Side
  qty: number
  risk_usd: number | null
  basis: RiskBasis
}

export interface Plan {
  /** Taken plans only. Absent from an older API. */
  position?: PlanPosition | null
  id: number
  status: PlanStatus
  /** The perpetual. */
  instrument: string
  /** The series the waves were counted on. */
  analysis_instrument: string
  timeframe: Timeframe
  scenario: PlanScenario
  setup_type: SetupType
  side: Side
  counter_trend: boolean
  entry: PlanEntry
  stop: PlanStop
  targets: PlanTarget[]
  reward_to_risk: number
  /** Perpetual minus spot when the plan was made. */
  basis: number
  basis_at: string
  sizing: PlanSizing
  warnings: PlanWarning[]
  hints: string[]
  note: string
  as_of: string
  created_at: string
  expires_at: string
  armed_at: string | null
  status_changed_at: string | null
  status_reason: string | null
  /** Oldest first. */
  journal: Journal[]
}

export interface Portfolio {
  equity_usd: number | null
  /** Armed and taken plans. */
  risk_usd: number
  risk_pct: number | null
  limit: number
  warning: string | null
  // The rest is absent from an older API. For the totals, null means "no fixed limit".
  equity_source?: 'manual' | 'bybit'
  equity_read_at?: string | null
  equity_old?: boolean
  matched_risk_usd?: number
  positions_risk_usd?: number | null
  total_risk_usd?: number | null
  total_risk_pct?: number | null
  unlimited?: boolean
  positions?: PositionRisk[]
  positions_read_at?: string | null
  positions_old?: boolean
}

export interface PlanList {
  /** Newest first. */
  plans: Plan[]
  portfolio: Portfolio
}

export interface JournalIn {
  taken: boolean
  fill_price?: number
  exit_price?: number
  notes?: string
}

export interface PlanListQuery {
  status?: PlanStatus[]
  limit?: number
}

export function planListPath(q: PlanListQuery): string {
  const params = new URLSearchParams()
  for (const status of [...(q.status ?? [])].sort()) params.append('status', status)
  if (q.limit !== undefined) params.set('limit', String(q.limit))
  const query = params.toString()
  return query ? `/plans?${query}` : '/plans'
}

export const fetchPlans = (q: PlanListQuery, signal?: AbortSignal) =>
  api<PlanList>(planListPath(q), { signal })

export const fetchPlan = (id: number, signal?: AbortSignal) => api<Plan>(`/plans/${id}`, { signal })

/** A write that gets no answer is given up, so its form does not wait for ever. */
export const WRITE_TIMEOUT_MS = 20_000

export const dismissPlan = (id: number) =>
  api<Plan>(`/plans/${id}/dismiss`, {
    method: 'POST',
    signal: AbortSignal.timeout(WRITE_TIMEOUT_MS),
  })

/** `key`: a UUID per entry. The API stores a key once, so a lost answer can be sent again. It goes
 * in the query because an older API refuses unknown body fields. */
export const postJournal = (id: number, body: JournalIn, key: string) =>
  api<Plan>(`/plans/${id}/journal?key=${encodeURIComponent(key)}`, {
    method: 'POST',
    body: JSON.stringify(body),
    signal: AbortSignal.timeout(WRITE_TIMEOUT_MS),
  })

export const SETUP_NAMES: Record<SetupType, string> = {
  wave_3: 'Wave 3 after wave 2',
  wave_5: 'Wave 5 after wave 4',
  wave_c: 'Wave C',
  end_of_correction: 'End of correction',
  triangle_thrust: 'Triangle thrust',
}

export const PLAN_STATUS_LABELS: Record<PlanStatus, string> = {
  proposed: 'Proposed',
  armed: 'Armed',
  taken: 'Taken',
  dismissed: 'Dismissed',
  expired: 'Expired',
  closed: 'Closed',
}

const lowerFirst = (s: string) => s.charAt(0).toLowerCase() + s.slice(1)

/** The tray's sentence for a `plan` event's payload; null when it cannot be read. */
export function describePlanEvent(payload: Record<string, unknown>): string | null {
  const { kind, side, setup_type, timeframe, reason, portfolio_warning } = payload
  if (side !== 'long' && side !== 'short') return null
  if (typeof timeframe !== 'string') return null
  const word = side === 'long' ? 'long' : 'short'
  const plan = `${side === 'long' ? 'Long' : 'Short'} plan`
  let text: string
  switch (kind) {
    case 'proposed': {
      const setup = SETUP_NAMES[setup_type as SetupType]
      if (!setup) return null
      text = `New ${word} plan: ${lowerFirst(setup)} on ${timeframe}`
      break
    }
    case 'armed':
      text = `${plan} armed: entry reached on ${timeframe}`
      break
    case 'expired':
      text = typeof reason === 'string' ? `${plan} expired: ${reason}` : `${plan} expired`
      break
    case 'dismissed':
      text = `${plan} dismissed`
      break
    case 'taken':
      text = `${plan} marked taken`
      break
    case 'closed':
      text = `${plan} closed`
      break
    case 'reopened':
      text = `${plan}: match taken back`
      break
    default:
      return null
  }
  return portfolio_warning === true ? `${text} · portfolio risk above your limit` : text
}
