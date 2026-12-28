/** The words of calibration (spec: Users and access; the verdicts of calibration/report.py). Pure. */
import { countText, localDayText, rangeText } from '@/lib/backtests'
import type {
  CalibrationBasis,
  CalibrationChange,
  FitStatus,
  Curve,
  CurveTest,
  Excluded,
  FittedOn,
  Tuning,
  Weights,
} from '@/lib/calibration'
import type { Timeframe } from '@/lib/contract'
import { inOrder } from '@/features/backtests/startForm'
import { exclusionText } from '@/features/backtests/report/exclusions'
import { candleList, candleName } from '@/features/backtests/words'
import { guidelineLabel } from '@/features/scenarios/breakdown'

export const BASIS_NAMES: Record<CalibrationBasis, string> = { counts: 'Counts', plans: 'Plans' }
export const NOUN: Record<CalibrationBasis, string> = { counts: 'count', plans: 'plan' }

export const timeframesText = (tfs: readonly Timeframe[]) => candleList(tfs)

export const fittedOnText = (on: FittedOn) =>
  `Fitted on backtest #${on.run_id}, ${rangeText(on.start, on.end)}, ${inOrder(on.timeframes).map(candleName).join(', ')}`

const signed = (v: number) => `${v > 0 ? '+' : v < 0 ? '−' : ''}${Math.abs(v).toFixed(3)}`

/** "412 cases, 14 months" */
const basisOf = (n: number, months?: number) =>
  `${countText(n, 'case')}${months === undefined ? '' : `, ${countText(months, 'month')}`}`

export function testSentence(test: CurveTest, curve: Curve | undefined): string {
  const tested = basisOf(test.n, test.months)
  const base = curve && curve.n ? `${Math.round((curve.hits / curve.n) * 100)}%` : 'the same rate'
  switch (test.verdict) {
    case 'better':
      return `On the test years (${tested}) the curve was closer to what happened than always saying ${base}.`
    case 'no_clear_difference':
      return `On the test years (${tested}) the curve was not clearly better than always saying ${base}.`
    case 'worse':
      return `On the test years (${tested}) the curve was further from what happened than always saying ${base}. Applying it is not advised.`
    case 'not_enough_data':
      return `The test years hold too little to judge the curve (${tested}).`
  }
}

/** The score behind a verdict; only what there is. */
export function brierText(
  brier: number | null,
  against: number | null,
  difference: number | null,
  low: number | null,
  high: number | null,
): string | null {
  if (brier === null) return null
  let text = `Error (Brier score) ${brier.toFixed(3)}`
  if (against !== null) text += ` against ${against.toFixed(3)}`
  if (difference !== null) {
    text += `; difference ${signed(difference)}`
    if (low !== null && high !== null) text += `, from ${signed(low)} to ${signed(high)}`
  }
  return `${text}. Lower is better.`
}

export function weightsVerdict(tuning: Tuning): string | null {
  const tested = basisOf(tuning.test)
  switch (tuning.verdict) {
    case 'better':
      return `On the test years (${tested}) the tuned weights were closer to what happened than the run’s weights.`
    case 'no_clear_difference':
      return `On the test years (${tested}) the tuned weights were not clearly better than the run’s weights.`
    case 'worse':
      return `On the test years (${tested}) the tuned weights were further from what happened than the run’s weights. Applying them is not advised.`
    case 'not_enough_data':
      return `The test years hold too little to judge the tuned weights (${tested}).`
    case null:
      return null
  }
}

export interface WeightChange {
  key: string
  label: string
  from: number
  to: number
}

/** The guidelines whose weight differs; a guideline that is absent weighs 1. */
export function weightChanges(from: Weights, to: Weights): WeightChange[] {
  const keys = [...new Set([...Object.keys(from), ...Object.keys(to)])].sort()
  return keys
    .map((key) => ({ key, label: guidelineLabel(key), from: from[key] ?? 1, to: to[key] ?? 1 }))
    .filter((c) => c.from !== c.to)
}

/** What a curve's timeframes left out of its sample, added up by reason. */
export function leftOut(
  excluded: Excluded,
  basis: CalibrationBasis,
  timeframes: readonly Timeframe[],
): [reason: string, n: number][] {
  const total = new Map<string, number>()
  for (const tf of timeframes) {
    for (const [reason, n] of Object.entries(excluded[basis]?.[tf] ?? {})) {
      total.set(reason, (total.get(reason) ?? 0) + n)
    }
  }
  return [...total].filter(([, n]) => n > 0).sort(([, a], [, b]) => b - a)
}

export function leftOutText(
  excluded: Excluded,
  basis: CalibrationBasis,
  timeframes: readonly Timeframe[],
): string | null {
  const found = leftOut(excluded, basis, timeframes)
  if (!found.length) return null
  const parts = found.map(([reason, n]) => `${countText(n, NOUN[basis])} ${exclusionText(reason)}`)
  return `Left out of the whole run on ${timeframesText(timeframes)}: ${parts.join('; ')}.`
}

/** From this share of a timeframe's counts on, the undecided ones are called out. */
export const UNDECIDED_SHARE = 0.1
/** Without the run's figures, from this many on. */
export const UNDECIDED_MANY = 30

export interface Undecided {
  timeframe: Timeframe
  n: number
  /** Of all counts shown on it; null: not known. */
  of: number | null
}

/** Timeframes where price had not decided many of the counts when the run ended. */
export function manyUndecided(
  excluded: Excluded,
  shown: Partial<Record<Timeframe, number>>,
): Undecided[] {
  const out: Undecided[] = []
  for (const timeframe of inOrder(Object.keys(excluded.counts ?? {}) as Timeframe[])) {
    const n = excluded.counts?.[timeframe]?.unresolved ?? 0
    const of = shown[timeframe] ?? null
    if (n > 0 && (of ? n / of >= UNDECIDED_SHARE : n >= UNDECIDED_MANY)) {
      out.push({ timeframe, n, of })
    }
  }
  return out
}

/** What the served curves are fitted on: everything resolved before the test years. */
export function fitSample(on: FittedOn, basis: CalibrationBasis): number | null {
  const p = on.periods[basis]
  return p ? p.train + p.train_to_validation + p.validation : null
}

export const FIT_STATUS: Record<FitStatus, string> = {
  queued: 'Queued',
  running: 'Running',
  succeeded: 'Finished',
  failed: 'Failed',
}

/**
 * The change that applied what comes back once the newest one is undone; null: nothing comes back,
 * or it lies before the loaded history. `history` newest first.
 */
export function comesBack(history: readonly CalibrationChange[]): CalibrationChange | null {
  // Undoing restores what the change below the newest one left in force.
  let left = history[1]
  while (left && left.kind !== 'applied') {
    // An undo left what was in force before the change it undid.
    const id: number | null = left.undoes_id
    const undone = history.findIndex((c) => c.id === id)
    left = undone < 0 ? undefined : history[undone + 1]
  }
  return left?.curves ? left : null
}

/** What is in force once the newest change is undone. */
export function afterUndo(history: readonly CalibrationChange[]): string {
  const back = comesBack(history)
  if (back) return `The calibration applied on ${localDayText(back.applied_at)} comes back.`
  return history[1]?.curves
    ? 'An earlier calibration comes back.'
    : 'No calibration will be in force. Members see only the share of the ranking.'
}
