/**
 * The gap ledger, fill statistics and seed reconciliation (GET /gaps, /gaps/stats,
 * /gaps/reconciliation). Mirrors backend/src/swellchart/api/gaps.py; change both together.
 * `*_pct` values are fractions: 0.01 means 1%. Times are ISO strings; `*_seconds` are seconds.
 */
import { api } from '@/lib/api'
import type { Direction, Timeframe } from '@/lib/contract'

export type GapKind = 'cme_session' | 'maintenance' | 'fvg'
export type GapTier = 'primary' | 'minor'
export type GapStatus = 'open' | 'partial' | 'filled'
export type GapSource = 'computed' | 'seed'
export type HiddenFilter = 'visible' | 'hidden' | 'all'
export type StatsDim = 'instrument' | 'kind' | 'tier' | 'tf' | 'direction' | 'size_bucket'
export type HorizonKey = '24h' | '7d' | '30d' | '90d' | 'to_date'
export type UnmatchedReason = 'no_history' | 'no_break' | 'no_gap' | 'outside_tolerance'

// GET /gaps -----------------------------------------------------------------------------------

/** The CME level as a spot or perpetual price: level minus the current basis. Approximate. */
export interface SpotEquivalent {
  approximate: true
  fill_target: number
  zone_low: number | null
  zone_high: number | null
  basis: number
  basis_at: string
  spot_instrument: string
}

export interface Gap {
  id: number
  instrument: string
  kind: GapKind
  tier: GapTier
  /** The FVG's timeframe; null for session gaps. */
  tf: Timeframe | null
  source: GapSource
  formed_at: string
  /** null for seed rows. */
  direction: Direction | null
  zone_low: number | null
  zone_high: number | null
  /** The CME level for session gaps. */
  fill_target: number
  contract_symbol: string | null
  basis_at_formation: number | null
  status: GapStatus
  fill_pct: number
  filled_at: string | null
  max_excursion: number | null
  hidden: boolean
  notes: string | null
  /** false: the fill state is not computed yet, so `status` is the default. */
  tracked: boolean
  /** Zone height over fill target; null for seed rows. */
  size_pct: number | null
  size_bucket: number | null
  age_seconds: number
  time_to_fill_seconds: number | null
  /** (fill_target - price) / price; positive when the target is above the price. */
  distance_pct: number | null
  /** BTC CME levels only. */
  spot_equivalent: SpotEquivalent | null
}

export interface Basis {
  basis: number
  at: string
  spot_instrument: string
}

export interface InstrumentPrice {
  instrument: string
  price: number
  price_at: string
  basis: Basis | null
}

export interface GapPage {
  as_of: string
  total: number
  has_more: boolean
  /** Newest first. */
  gaps: Gap[]
  prices: InstrumentPrice[]
}

// GET /gaps/stats -----------------------------------------------------------------------------

export interface FillRate {
  horizon: HorizonKey
  seconds: number | null
  /** null: no gap was followed that long (see `beyond`). */
  rate: number | null
  filled: number
  censored: number
  beyond: number
}

/**
 * A Kaplan–Meier step at a fill time (fill times only, thinned to about 300 points with the last
 * one kept); clients prepend (0, 1).
 */
export interface CurvePoint {
  seconds: number
  survival: number
  at_risk: number
}

export interface StatsKey {
  instrument: string | null
  kind: GapKind | null
  tier: GapTier | null
  tf: Timeframe | null
  direction: Direction | null
  size_bucket: number | null
}

export interface GapStatsGroup {
  key: StatsKey
  n: number
  filled: number
  /** Censored: open or partial. */
  open: number
  /** Gaps of this group with no fill state yet: not in `n`. */
  untracked: number
  median_seconds: number | null
  /** 24h, 7d, 30d, 90d, to_date. */
  rates: FillRate[]
  curve: CurvePoint[] | null
}

export interface SizeBucket {
  index: number
  low_pct: number
  high_pct: number | null
  label: string
}

export interface Watermark {
  instrument: string
  tracked_until: string
}

export interface GapStats {
  as_of: string
  group_by: StatsDim[]
  size_buckets: SizeBucket[]
  tracked_until: Watermark[]
  /** Every group's untracked gaps together. */
  untracked: number
  groups: GapStatsGroup[]
}

// GET /gaps/reconciliation --------------------------------------------------------------------

export interface SeedLevel {
  reopen_date: string
  level: number
  status_on_list: 'open' | 'filled'
  marked_invalid: boolean
}

export interface MatchedGap {
  id: number
  kind: GapKind
  tier: GapTier
  formed_at: string
  direction: Direction
  zone_low: number
  zone_high: number
  fill_target: number
  contract_symbol: string | null
  status: GapStatus
  fill_pct: number
  filled_at: string | null
  tracked: boolean
}

export interface SeedRow {
  seed: SeedLevel
  seed_gap_id: number | null
  week_start: string
  week_end: string
  matched: MatchedGap | null
  distance_pct: number | null
  /** null: unmatched, or matched but not tracked yet. */
  agrees: boolean | null
  reason: UnmatchedReason | null
  explanation: string
  hints: string[]
}

export interface ReconciliationSummary {
  seeds: number
  matched: number
  agree: number
  disagree: number
  no_verdict: number
  unmatched: number
}

export interface Reconciliation {
  instrument: string
  tolerance_pct: number
  as_of: string
  tracked_until: string | null
  summary: ReconciliationSummary
  /** In the order of the list. */
  rows: SeedRow[]
}

// Requests ------------------------------------------------------------------------------------

export interface GapQuery {
  id?: number[] // at most 100
  instrument?: string[]
  kind?: GapKind[]
  status?: GapStatus[]
  tier?: GapTier[]
  tf?: Timeframe[]
  hidden?: HiddenFilter
  source?: GapSource | 'all'
  formed_from?: string
  formed_to?: string
  limit?: number
  offset?: number
}

export interface GapStatsQuery {
  instrument?: string[]
  kind?: GapKind[]
  tier?: GapTier[]
  tf?: Timeframe[]
  direction?: Direction[]
  size_bucket?: number[]
  formed_from?: string
  formed_to?: string
  group_by?: StatsDim[]
  curve?: boolean
}

type Param = string | number | boolean | readonly (string | number)[] | undefined

/** '/gaps' + '?a=1&a=2': arrays repeat their key; undefined and empty arrays are left out. */
function withQuery(path: string, params: Record<string, Param>): string {
  const search = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined) continue
    if (Array.isArray(value)) for (const item of value) search.append(key, String(item))
    else search.append(key, String(value))
  }
  const text = search.toString()
  return text ? `${path}?${text}` : path
}

export function gapsPath(q: GapQuery = {}): string {
  return withQuery('/gaps', { ...q })
}

export function gapStatsPath(q: GapStatsQuery = {}): string {
  return withQuery('/gaps/stats', { ...q })
}

export const fetchGaps = (q?: GapQuery) => api<GapPage>(gapsPath(q))
export const fetchGapStats = (q?: GapStatsQuery) => api<GapStats>(gapStatsPath(q))
export const fetchReconciliation = () => api<Reconciliation>('/gaps/reconciliation')
