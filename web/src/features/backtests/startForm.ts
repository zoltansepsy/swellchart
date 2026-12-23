import type { Backtest, BacktestIn, BacktestStatus, RangeIn } from '@/lib/backtests'
import { lastDay } from '@/lib/backtests'
import type { Timeframe } from '@/lib/contract'

/** Shortest first, as they are shown. */
export const TIMEFRAME_ORDER: readonly Timeframe[] = ['15m', '1h', '4h', '1d', '1w']
export const DEFAULT_FROM = '2018-01-01'

/** A run's status in words, as the badge shows it (a succeeded run has "finished"). */
export const STATUS_WORDS: Record<BacktestStatus, string> = {
  queued: 'queued',
  running: 'running',
  succeeded: 'finished',
  failed: 'failed',
  cancelled: 'cancelled',
}

export const inOrder = (timeframes: readonly Timeframe[]) =>
  TIMEFRAME_ORDER.filter((tf) => timeframes.includes(tf))

export interface StartValues {
  /** YYYY-MM-DD */
  from: string
  /** The last day included. */
  to: string
  timeframes: Timeframe[]
  equity: string
}

const DAY_MS = 86_400_000
const day = (ms: number) => new Date(ms).toISOString().slice(0, 10)

export const yesterday = (now: number) => day(now - DAY_MS)

/** A real calendar day written YYYY-MM-DD. */
export function isDay(value: string): boolean {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return false
  const ms = Date.parse(value)
  return !Number.isNaN(ms) && day(ms) === value
}

export function lastYear(now: number): { from: string; to: string } {
  const to = yesterday(now)
  const back = new Date(to)
  back.setUTCFullYear(back.getUTCFullYear() - 1)
  return { from: day(back.getTime() + DAY_MS), to }
}

/**
 * The form as it opens. `params` can prefill it (`Run again`): values that do not read are
 * ignored, and nothing here ever starts a run.
 */
export function initialValues(
  params: URLSearchParams,
  analysed: readonly Timeframe[],
  equity: number | null,
  now: number,
  backfillStart: string,
): StartValues {
  const all = inOrder(analysed)
  const without15m = all.filter((tf) => tf !== '15m')
  const asked = inOrder((params.get('tf')?.split(',') ?? []) as Timeframe[]).filter((tf) =>
    all.includes(tf),
  )
  const from = params.get('from') ?? ''
  // The default must not lie before the stored history, which an admin can set later.
  const start = DEFAULT_FROM < backfillStart ? backfillStart : DEFAULT_FROM
  const to = params.get('to') ?? ''
  return {
    from: isDay(from) ? from : start,
    to: isDay(to) && to <= yesterday(now) ? to : yesterday(now),
    timeframes: asked.length ? asked : without15m.length ? without15m : all,
    equity: equity === null ? '' : String(equity),
  }
}

export interface StartErrors {
  from?: string
  to?: string
  equity?: string
}

export function startErrors(values: StartValues, backfillStart: string, now: number): StartErrors {
  const errors: StartErrors = {}
  if (!isDay(values.from)) errors.from = 'Enter a date.'
  else if (values.from < backfillStart) errors.from = `The stored history begins ${backfillStart}.`
  if (!isDay(values.to)) errors.to = 'Enter a date.'
  else if (values.to > yesterday(now)) errors.to = 'Enter a day before today.'
  else if (isDay(values.from) && values.to < values.from) errors.to = 'Before the first day.'
  const equity = Number(values.equity)
  if (!(values.equity.trim() !== '' && Number.isFinite(equity) && equity > 0))
    errors.equity = 'Enter an amount above 0.'
  return errors
}

/** `end` is exclusive: the day after the last one included. */
export function toRange(values: Pick<StartValues, 'from' | 'to'>): RangeIn {
  return { start: values.from, end: day(Date.parse(values.to) + DAY_MS) }
}

export function toBody(values: StartValues): BacktestIn {
  return {
    ...toRange(values),
    equity_usd: Number(values.equity),
    timeframes: inOrder(values.timeframes),
  }
}

/** Whether the chosen set leaves a gap between its lowest timeframe and 1w. */
export function skipsATimeframe(
  chosen: readonly Timeframe[],
  analysed: readonly Timeframe[],
): boolean {
  const all = inOrder(analysed)
  const first = all.findIndex((tf) => chosen.includes(tf))
  return first >= 0 && all.slice(first).some((tf) => !chosen.includes(tf))
}

export function runAgainHref(run: Backtest): string {
  const params = new URLSearchParams({
    new: '1',
    from: run.requested_start,
    to: lastDay(run.requested_end),
  })
  if (run.timeframes) params.set('tf', inOrder(run.timeframes).join(','))
  return `/backtests?${params}`
}
