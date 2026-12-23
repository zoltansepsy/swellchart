/**
 * Calibration (GET /calibration and /calibration/history, the fits under /calibration/fits, POST
 * apply and revert; spec: Users and access). Mirrors backend/src/swellchart/api/calibration.py and
 * calibration/model.py; change both together. Probabilities and rates are fractions.
 *
 * Imports nothing from features/.
 */
import { api } from '@/lib/api'
import type { Timeframe } from '@/lib/contract'

/** The first day of the test years, as in calibration/periods.py (TEST). */
export const TEST_START = '2025-01-01'

export type CalibrationBasis = 'counts' | 'plans'
export type CalibrationMethod = 'replayed' | 'rescored'
export type CalibrationKind = 'applied' | 'reverted'
export type FitStatus = 'queued' | 'running' | 'succeeded' | 'failed'
export type Verdict = 'better' | 'worse' | 'no_clear_difference' | 'not_enough_data'
export type TuningStatus = 'tuned' | 'kept' | 'not_enough_data' | 'unavailable'

/** Guideline key to weight; a guideline that is absent weighs 1. */
export type Weights = Record<string, number>

/** Counts or plans a curve could not use: basis, timeframe, reason. */
export type Excluded = Partial<
  Record<CalibrationBasis, Partial<Record<Timeframe, Record<string, number>>>>
>

export interface CurveBlock {
  low: number
  high: number
  n: number
  hits: number
  rate: number
  ci_low: number
  ci_high: number
}

export interface Curve {
  basis: CalibrationBasis
  /** Fitted on several timeframes together. */
  pooled: boolean
  /** The ones its observations come from. */
  timeframes: Timeframe[]
  /** The ones it is used for. */
  covers: Timeframe[]
  samples: Partial<Record<Timeframe, number>>
  n: number
  hits: number
  blocks: CurveBlock[]
}

export interface Bin {
  low: number
  high: number
  n: number
  hits: number
  mean_confidence: number
  rate: number
  ci_low: number
  ci_high: number
}

export interface Reliability {
  n: number
  hits: number
  proxies: number
  /** Left out, by reason. */
  excluded: Record<string, number>
  bins: Bin[]
  by_timeframe: Partial<Record<Timeframe, Bin[]>>
}

export interface CurveTest {
  basis: CalibrationBasis
  covers: Timeframe[]
  n: number
  months: number
  brier: number | null
  base_brier: number | null
  difference: number | null
  low: number | null
  high: number | null
  verdict: Verdict
  bins: Bin[]
}

export interface CurveSet {
  method: CalibrationMethod
  weights: Weights
  curves: Curve[]
  tests: CurveTest[]
  /** Why a basis has no curve. */
  missing: Partial<Record<CalibrationBasis, string>>
}

export interface PeriodCounts {
  train: number
  validation: number
  test: number
  train_to_validation: number
  purged: number
  before: number
}

export interface FittedOn {
  run_id: number
  instrument: string
  start: string
  end: string
  timeframes: Timeframe[]
  engine_version: string
  settings_hash: string
  context: Record<string, unknown>
  min_reward_to_risk: number
  periods: Partial<Record<CalibrationBasis, PeriodCounts>>
}

export interface Candidate {
  strength: number
  weights: Weights
  training_loss: number
  validation_loss: number
}

export interface PlanEffect {
  period: 'train' | 'validation' | 'test'
  plans_before: number
  plans_after: number
  expectancy_before: number | null
  expectancy_after: number | null
}

export interface Tuning {
  status: TuningStatus
  detail: string
  weights_run: Weights
  weights_tuned: Weights | null
  candidates: Candidate[]
  training: number
  validation: number
  test: number
  test_brier_run: number | null
  test_brier_tuned: number | null
  difference: number | null
  low: number | null
  high: number | null
  verdict: Verdict | null
  plan_effect: PlanEffect[]
}

export interface FitReport {
  version: number
  fitted_on: FittedOn
  /** Fits that looked at the same test years before this one. */
  earlier_fits: number
  /** Of the count observations, those price decided only after the count had left the set. */
  decided_after_left: number
  excluded: Excluded
  replayed: CurveSet
  tuning: Tuning | null
  rescored: CurveSet | null
  notes: string[]
}

export interface Fit {
  id: number
  backtest_id: number
  tune: boolean
  status: FitStatus
  engine_version: string
  error: string | null
  /** Why it is still queued. */
  detail: string | null
  /** Null until it succeeded. */
  excluded: Excluded | null
  created_at: string
  started_at: string | null
  finished_at: string | null
}

export interface FitDetail extends Fit {
  report: FitReport | null
  /** Why the fit cannot be applied now; null: it can. */
  blocked: { curves: string | null; weights: string | null }
}

export interface Applied {
  id: number
  curves: Curve[]
  method: CalibrationMethod
  fitted_on: FittedOn
  weights: Weights
  applied_at: string
  /** Admins only. */
  applied_by: string | null
  /** False: no calibrated figure is shown, for the reasons below. */
  valid: boolean
  stale_reasons: string[]
}

export interface Calibration {
  current: Applied | null
  /** What `expected_current` takes; an undo can leave no curves. */
  latest_change_id: number | null
}

export interface CalibrationChange {
  id: number
  kind: CalibrationKind
  applied_at: string
  applied_by: string | null
  fit_id: number | null
  undoes_id: number | null
  curves: Curve[] | null
  method: CalibrationMethod | null
  engine_version: string | null
  fitted_on: FittedOn | null
  weights_before: Weights
  weights_after: Weights
}

/** A write that gets no answer is given up, so its dialog does not wait for ever. */
const WRITE_TIMEOUT_MS = 30_000
const post = <T>(path: string, body: unknown) =>
  api<T>(path, {
    method: 'POST',
    body: JSON.stringify(body),
    signal: AbortSignal.timeout(WRITE_TIMEOUT_MS),
  })

export const getCalibration = (signal?: AbortSignal) => api<Calibration>('/calibration', { signal })

export const getCalibrationHistory = (signal?: AbortSignal) =>
  api<{ changes: CalibrationChange[] }>('/calibration/history', { signal })

export const listFits = (signal?: AbortSignal) =>
  api<{ fits: Fit[] }>('/calibration/fits', { signal })

export const getFit = (id: number, signal?: AbortSignal) =>
  api<FitDetail>(`/calibration/fits/${id}`, { signal })

export const startFit = (body: { backtest_id: number; tune: boolean }) =>
  post<Fit>('/calibration/fits', body)

export const applyFit = (id: number, body: { weights: boolean; expected_current: number | null }) =>
  post<Calibration>(`/calibration/fits/${id}/apply`, body)

export const revertCalibration = (body: { expected_current: number; keep_weights: boolean }) =>
  post<Calibration>('/calibration/revert', body)
