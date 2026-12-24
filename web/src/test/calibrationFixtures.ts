/** Calibrations and fits for stories and tests. */
import type { QueryClient } from '@tanstack/react-query'

import { calibrationKeys } from '@/features/backtests/api'
import type {
  Applied,
  Calibration,
  CalibrationBasis,
  CalibrationChange,
  Curve,
  CurveSet,
  Fit,
  FitDetail,
  FitReport,
  FittedOn,
  Tuning,
  Verdict,
} from '@/lib/calibration'
import type { CalibratedLikelihood, Timeframe } from '@/lib/contract'
import type { Plan } from '@/lib/plans'
import { fixtureReliability } from '@/test/backtestFixtures'

export const countFigure = (over: Partial<CalibratedLikelihood> = {}): CalibratedLikelihood => ({
  probability: 0.43,
  sample_size: 214,
  low: 0.36,
  high: 0.5,
  basis: 'counts',
  pooled: false,
  timeframes: ['4h'],
  method: 'replayed',
  ...over,
})

export const planFigure = (over: Partial<CalibratedLikelihood> = {}) =>
  countFigure({
    probability: 0.41,
    sample_size: 96,
    low: 0.31,
    high: 0.51,
    basis: 'plans',
    ...over,
  })

/** A plan whose count carries a figure from closed plans. */
export const withFigure = (plan: Plan): Plan => ({
  ...plan,
  scenario: { ...plan.scenario, calibrated: planFigure() },
})

export function fixtureCurveOf(
  basis: CalibrationBasis,
  covers: Timeframe[],
  from: Timeframe[],
  n: number,
): Curve {
  const rates = [0.3, 0.36, 0.45, 0.55]
  const edges = [0.08, 0.2, 0.3, 0.45, 0.75]
  return {
    basis,
    pooled: from.length > 1,
    timeframes: from,
    covers,
    samples: Object.fromEntries(from.map((tf) => [tf, Math.round(n / from.length)])),
    n,
    hits: Math.round(n * 0.38),
    blocks: rates.map((rate, i) => ({
      low: edges[i]!,
      high: edges[i + 1]!,
      n: Math.round(n / 4),
      hits: Math.round((n / 4) * rate),
      rate,
      ci_low: rate - 0.05,
      ci_high: rate + 0.05,
    })),
  }
}

export function fixtureSet(method: 'replayed' | 'rescored', verdict: Verdict = 'better'): CurveSet {
  const curves = [
    fixtureCurveOf('counts', ['1h'], ['1h'], 2140),
    fixtureCurveOf('counts', ['1d', '1w'], ['1h', '4h', '1d', '1w'], 3214),
  ]
  return {
    method,
    weights: {},
    curves,
    tests: curves.map((c) => ({
      basis: c.basis,
      covers: c.covers,
      n: 412,
      months: 14,
      brier: 0.212,
      base_brier: 0.22,
      difference: -0.008,
      low: -0.015,
      high: -0.001,
      verdict,
      // Wide groups, as a curve fitted before engine 0.5.0 has: up to 80%.
      bins: fixtureReliability(412, {}, { from: 0.1, width: 0.1 }).bins,
    })),
    missing: { plans: '64 plans were made and resolved between 2018 and 2025: a curve needs 100.' },
  }
}

export const fixtureFittedOn = (over: Partial<FittedOn> = {}): FittedOn => ({
  run_id: 7,
  instrument: 'BTCUSDT@binance-spot',
  start: '2018-01-01',
  end: '2026-12-21',
  timeframes: ['1w', '1d', '4h', '1h'],
  engine_version: '0.4.0',
  settings_hash: 'abc',
  context: {},
  min_reward_to_risk: 2,
  periods: {
    counts: {
      train: 2400,
      validation: 700,
      test: 900,
      train_to_validation: 114,
      purged: 20,
      before: 0,
    },
    plans: {
      train: 420,
      validation: 180,
      test: 190,
      train_to_validation: 40,
      purged: 6,
      before: 0,
    },
  },
  ...over,
})

export const fixtureTuning = (over: Partial<Tuning> = {}): Tuning => ({
  status: 'tuned',
  detail:
    'Three weights changed, and validation preferred the change by more than one standard error.',
  weights_run: {},
  weights_tuned: { momentum: 2, volume: 0.5, w3_extension: 4 },
  candidates: [],
  training: 2400,
  validation: 700,
  test: 900,
  test_brier_run: 0.212,
  test_brier_tuned: 0.211,
  difference: -0.001,
  low: -0.004,
  high: 0.002,
  verdict: 'no_clear_difference',
  plan_effect: [
    {
      period: 'validation',
      plans_before: 220,
      plans_after: 201,
      expectancy_before: 0.11,
      expectancy_after: 0.14,
    },
    {
      period: 'test',
      plans_before: 236,
      plans_after: 215,
      expectancy_before: 0.05,
      expectancy_after: 0.06,
    },
  ],
  ...over,
})

export function fixtureFitReport(over: Partial<FitReport> = {}): FitReport {
  return {
    version: 1,
    fitted_on: fixtureFittedOn(),
    earlier_fits: 0,
    decided_after_left: 640,
    excluded: {
      counts: {
        '1h': { no_open_target: 210, unresolved: 24 },
        '1d': { unresolved: 55, no_open_target: 18 },
        '1w': { unresolved: 30 },
      },
      plans: { '1h': { expired: 180, missed: 60 }, '1d': { expired: 12 } },
    },
    replayed: fixtureSet('replayed'),
    tuning: null,
    rescored: null,
    notes: ['Figures describe what past counts did. They are not a forecast.'],
    ...over,
  }
}

export const tunedReport = (over: Partial<FitReport> = {}) =>
  fixtureFitReport({
    tuning: fixtureTuning(),
    rescored: fixtureSet('rescored', 'no_clear_difference'),
    earlier_fits: 2,
    ...over,
  })

export const notEnoughReport = () =>
  fixtureFitReport({
    replayed: {
      method: 'replayed',
      weights: {},
      curves: [],
      tests: [],
      missing: {
        counts: '41 counts were made and resolved between 2018 and 2025: a curve needs 100.',
        plans: '3 plans were made and resolved between 2018 and 2025: a curve needs 100.',
      },
    },
    tuning: fixtureTuning({
      status: 'not_enough_data',
      detail: 'Tuning needs 1000 training and 200 validation counts: there are 41 and 0.',
      weights_tuned: null,
      plan_effect: [],
      verdict: null,
    }),
  })

export const fixtureFit = (over: Partial<Fit> = {}): Fit => ({
  id: 3,
  backtest_id: 7,
  tune: true,
  status: 'succeeded',
  engine_version: '0.4.0',
  error: null,
  detail: null,
  excluded: fixtureFitReport().excluded,
  created_at: '2026-12-20T21:00:00Z',
  started_at: '2026-12-20T21:01:00Z',
  finished_at: '2026-12-20T21:02:00Z',
  ...over,
})

export const fixtureDetailOf = (report: FitReport, over: Partial<FitDetail> = {}): FitDetail => ({
  ...fixtureFit(),
  report,
  blocked: {
    curves: report.replayed.curves.length
      ? null
      : 'This fit has no curve: too little data resolved before 2025.',
    weights: report.rescored ? null : 'This fit has no tuned weights to apply.',
  },
  ...over,
})

export const fixtureApplied = (over: Partial<Applied> = {}): Applied => ({
  id: 12,
  curves: fixtureSet('replayed').curves,
  method: 'replayed',
  fitted_on: fixtureFittedOn(),
  weights: {},
  applied_at: '2026-12-20T14:05:00Z',
  applied_by: 'Owner',
  valid: true,
  stale_reasons: [],
  ...over,
})

export const inForce = (over: Partial<Applied> = {}): Calibration => ({
  current: fixtureApplied(over),
  latest_change_id: 12,
})
export const stale = () =>
  inForce({
    valid: false,
    stale_reasons: ['engine version: 0.4.0 → 0.4.1', 'waves.confidence_temperature: 1.0 → 1.2'],
  })
export const noCalibration: Calibration = { current: null, latest_change_id: null }

export function fixtureChange(over: Partial<CalibrationChange> = {}): CalibrationChange {
  return {
    id: 12,
    kind: 'applied',
    applied_at: '2026-12-20T14:05:00Z',
    applied_by: 'Owner',
    fit_id: 3,
    undoes_id: null,
    curves: fixtureSet('replayed').curves,
    method: 'replayed',
    engine_version: '0.4.0',
    fitted_on: fixtureFittedOn(),
    weights_before: {},
    weights_after: {},
    ...over,
  }
}

export const fixtureHistory = (): CalibrationChange[] => [
  fixtureChange({
    method: 'rescored',
    weights_after: { momentum: 2, volume: 0.5 },
  }),
  fixtureChange({ id: 11, fit_id: 2, applied_at: '2026-12-12T09:30:00Z' }),
]

interface SeedOptions {
  calibration?: Calibration
  history?: CalibrationChange[]
  fits?: Fit[]
  detail?: FitDetail
}

export function seedCalibration(
  client: QueryClient,
  { calibration = noCalibration, history = [], fits = [], detail }: SeedOptions = {},
) {
  client.setQueryData(calibrationKeys.current, calibration)
  client.setQueryData(calibrationKeys.history, history)
  client.setQueryData(calibrationKeys.fits, fits)
  if (detail) client.setQueryData(calibrationKeys.fit(detail.id), detail)
}
