/**
 * Backtests (POST /backtests and /backtests/estimate, GET /backtests, /backtests/{id} and
 * /backtests/{id}/curve, POST /backtests/{id}/cancel; spec: Walk-forward replay). Mirrors
 * backend/src/swellchart/api/backtests.py; change both together. Dates are YYYY-MM-DD, `end` is
 * exclusive, times are ISO strings and rates are fractions.
 *
 * Imports nothing from features/.
 */
import { api } from '@/lib/api'
import type { Reliability, CalibrationBasis } from '@/lib/calibration'
import type { Timeframe } from '@/lib/contract'
import type { SetupType } from '@/lib/plans'

export type BacktestStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled'
export type ChunkStatus = 'pending' | 'running' | 'succeeded' | 'failed'

export interface RangeIn {
  /** Default: the BTC wave series. */
  instrument?: string
  start: string
  /** Exclusive. Default: today (UTC). */
  end?: string
}

export interface BacktestIn extends RangeIn {
  equity_usd?: number
  timeframes?: Timeframe[]
}

export interface TimeframeCost {
  timeframe: Timeframe
  /** Wall time it adds: a run takes the sum of its timeframes. */
  seconds: number
  cpu_seconds: number
}

export interface BacktestEstimate {
  instrument: string
  plan_instrument: string
  start: string
  end: string
  requested_start: string
  requested_end: string
  trim_reason: string | null
  years: number
  workers: number
  service_seen: boolean
  timeframes: TimeframeCost[]
}

export interface Chunk {
  year: number
  status: ChunkStatus
  progress: number
  error: string | null
  started_at: string | null
  finished_at: string | null
}

export interface PlanStats {
  plans: number
  plans_per_month: number
  filled: number
  closed: number
  open: number
  expired: number
  missed: number
  unknown: number
  wins: number
  losses: number
  win_rate: number | null
  avg_r: number | null
  avg_win_r: number | null
  avg_loss_r: number | null
  expectancy_r: number | null
  total_r: number
  max_drawdown_r: number
  avg_hours_in_trade: number | null
  median_hours_in_trade: number | null
  pnl_usd: number
}

export interface ScenarioStats {
  scenarios: number
  resolved: number
  unresolved: number
  invalidated: number
  target_first: number
  share_invalidated: number | null
  share_target_first: number | null
  superseded: number
  dropped: number
  neither: number
}

/** Groups with no rows are absent, not zeros. */
export interface PlanGroups {
  all: PlanStats
  by_setup: Partial<Record<SetupType, PlanStats>>
  by_setup_and_confidence: Partial<Record<SetupType, Record<string, PlanStats>>>
  by_timeframe: Partial<Record<Timeframe, PlanStats>>
  by_confidence: Record<string, PlanStats>
  proxy: PlanStats
}

export interface ScenarioGroups {
  all: ScenarioStats
  by_timeframe: Partial<Record<Timeframe, ScenarioStats>>
  by_confidence: Record<string, ScenarioStats>
  by_timeframe_and_confidence: Partial<Record<Timeframe, Record<string, ScenarioStats>>>
}

export interface YearCoverage {
  year: number
  months_in_range: number
  months_with_data: number
  /** YYYY-MM */
  missing_months: string[]
  covered_days: number
  missing_minutes: Record<string, number>
  closes: number
  closes_without_basis: number
}

export interface BacktestReport {
  version: number
  engine_version: string
  instrument: string
  plan_instrument: string
  range: { start: string; end: string; months?: number; covered_days?: number }
  requested: Record<string, string>
  trim_reason: string | null
  coverage: YearCoverage[]
  warnings: string[]
  equity_usd: number
  costs: Record<string, number>
  confidence_buckets: number[]
  proxy_until: string | null
  plans: PlanGroups
  scenarios: ScenarioGroups
  chunks: Record<string, unknown>[]
  /** The distinct setups by what became of them. Null or absent: before version 3. */
  setups?: Record<string, number> | null
  /** Null or absent: a version 1 report. */
  calibration?: Record<CalibrationBasis, Reliability> | null
}

export interface BacktestSummary {
  id: number
  status: BacktestStatus
  instrument: string
  plan_instrument: string
  start: string
  end: string
  requested_start: string
  requested_end: string
  trim_reason: string | null
  /** Null in the list. */
  timeframes: Timeframe[] | null
  /** Without the time in the queue. */
  estimated_seconds: number | null
  equity_usd: number
  /** Where the equity and fee came from. Null for older runs, absent from an older API. */
  equity_source?: 'manual' | 'bybit' | 'request' | null
  equity_read_at?: string | null
  fee_source?: 'own' | 'account' | 'default' | null
  progress: number
  chunks_total: number
  chunks_done: number
  error: string | null
  created_at: string
  started_at: string | null
  finished_at: string | null
}

export interface Backtest extends BacktestSummary {
  chunks: Chunk[]
  report: BacktestReport | null
  /** Why it is still queued. */
  detail?: string | null
}

/** The closed trades in exit order, as columns. */
export interface CurveTrades {
  exit_at: number[]
  r: number[]
  setup_type: SetupType[]
  timeframe: Timeframe[]
  proxy: boolean[]
}

export const listBacktests = (signal?: AbortSignal) =>
  api<{ runs: BacktestSummary[] }>('/backtests', { signal })

export const getBacktest = (id: number, signal?: AbortSignal) =>
  api<Backtest>(`/backtests/${id}`, { signal })

export const getCurveTrades = (id: number, signal?: AbortSignal) =>
  api<CurveTrades>(`/backtests/${id}/curve`, { signal })

export const estimateBacktest = (range: RangeIn, signal?: AbortSignal) =>
  api<BacktestEstimate>('/backtests/estimate', {
    method: 'POST',
    body: JSON.stringify(range),
    signal,
  })

/** A write that gets no answer is given up, so its form does not wait for ever. */
const WRITE_TIMEOUT_MS = 30_000

export const startBacktest = (body: BacktestIn) =>
  api<Backtest>('/backtests', {
    method: 'POST',
    body: JSON.stringify(body),
    signal: AbortSignal.timeout(WRITE_TIMEOUT_MS),
  })

export const cancelBacktest = (id: number) =>
  api<{ id: number; status: BacktestStatus }>(`/backtests/${id}/cancel`, {
    method: 'POST',
    signal: AbortSignal.timeout(WRITE_TIMEOUT_MS),
  })

export const isActive = (status: BacktestStatus) => status === 'queued' || status === 'running'

// Texts. All pure.

/** Below this many closed trades or counts a rate is marked "few" (the size of a calibration block). */
export const FEW = 30

const dayFormat = new Intl.DateTimeFormat('en-GB', {
  timeZone: 'UTC',
  day: 'numeric',
  month: 'short',
  year: 'numeric',
})

const DAY_MS = 86_400_000

/** A YYYY-MM-DD date, or a time, as "22 Dec 2025" (UTC). */
export function dayText(date: string | number): string {
  const at = new Date(date)
  return Number.isNaN(at.getTime()) ? '—' : dayFormat.format(at)
}

/** The day of a moment in local time, "13 Dec 2026", as `momentText` gives it. */
export function localDayText(iso: string, timeZone?: string): string {
  const at = new Date(iso)
  if (Number.isNaN(at.getTime())) return '—'
  return new Intl.DateTimeFormat('en-GB', {
    timeZone,
    day: 'numeric',
    month: 'short',
    year: 'numeric',
  }).format(at)
}

/** The day before an exclusive end. */
export function lastDay(end: string): string {
  return new Date(Date.parse(end) - DAY_MS).toISOString().slice(0, 10)
}

/** `end` is exclusive in the API: the screen always shows the last day included. */
export function rangeText(start: string, end: string): string {
  return `${dayText(start)} to ${dayText(lastDay(end))}`
}

/** Local time with the year, "20 Dec 2026, 14:05". */
export function momentText(iso: string, timeZone?: string): string {
  const at = new Date(iso)
  if (Number.isNaN(at.getTime())) return '—'
  return new Intl.DateTimeFormat('en-GB', {
    timeZone,
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    hourCycle: 'h23',
  }).format(at)
}

/** "<1 min", "14 min", "1.8 h", "13 h", "1 day 15 h". */
export function durationText(seconds: number): string {
  const minutes = Math.round(seconds / 60)
  if (seconds < 60) return '<1 min'
  if (minutes < 90) return `${minutes} min`
  const hours = seconds / 3600
  const tenths = Math.round(hours * 10) / 10
  if (tenths < 10) return `${tenths} h`
  const whole = Math.round(hours)
  if (whole < 24) return `${whole} h`
  const days = Math.floor(whole / 24)
  const rest = whole % 24
  const text = `${days} ${days === 1 ? 'day' : 'days'}`
  return rest ? `${text} ${rest} h` : text
}

/**
 * A result in times the risk: "+1.23", "−0.50", "0.00" (a true minus sign); "—" for none. The unit
 * stands beside it in words.
 */
export function rText(r: number | null | undefined): string {
  if (r === null || r === undefined || !Number.isFinite(r)) return '—'
  const text = Math.abs(r).toFixed(2)
  if (Number(text) === 0) return '0.00'
  return `${r > 0 ? '+' : '−'}${text}`
}

/** A fraction as a whole percent, "—" for none. */
export function shareText(share: number | null | undefined): string {
  if (share === null || share === undefined || !Number.isFinite(share)) return '—'
  return `${Math.round(share * 100)}%`
}

const percent = (s: string) => Math.round(Number(s) * 1000) / 10

/** A likelihood bucket's label: "<0.2" → "below 20%", "0.2-0.35" → "20–35%", ">=0.8" → "80% and over". */
export function bucketText(label: string): string {
  if (label.startsWith('<')) return `below ${percent(label.slice(1))}%`
  if (label.startsWith('>=')) return `${percent(label.slice(2))}% and over`
  const [low = '', high] = label.split('-')
  return high === undefined ? label : `${percent(low)}–${percent(high)}%`
}

export const countText = (n: number, one: string, many = `${one}s`) =>
  `${n.toLocaleString('en-US')} ${n === 1 ? one : many}`

const VENUES: Record<string, string> = { binance: 'Binance', bybit: 'Bybit', bitstamp: 'Bitstamp' }
const KINDS: Record<string, string> = { spot: 'spot', perp: 'perpetual' }

function market(key: string) {
  const match = /^([^@]+)@([a-z]+)-([a-z]+)$/.exec(key)
  if (!match) return null
  const [, symbol, venue, kind] = match
  return { symbol: symbol!, venue: VENUES[venue!] ?? venue!, kind: KINDS[kind!] ?? kind! }
}

/** "BTCUSDT on Binance spot, plans on the Bybit perpetual". */
export function marketText(instrument: string, planInstrument: string): string {
  const wave = market(instrument)
  const plan = market(planInstrument)
  if (!wave || !plan) return `${instrument}, plans on ${planInstrument}`
  return `${wave.symbol} on ${wave.venue} ${wave.kind}, plans on the ${plan.venue} ${plan.kind}`
}

/** "1h, 4h, 1d and 1w". */
export function listText(items: readonly string[]): string {
  if (items.length < 2) return items.join('')
  return `${items.slice(0, -1).join(', ')} and ${items.at(-1)}`
}

/** CPU time as "3.2 hours" (whole from ten up). */
export function cpuHoursText(seconds: number): string {
  const hours = seconds / 3600
  const tenths = Math.round(hours * 10) / 10
  const text = tenths < 10 ? String(tenths) : String(Math.round(hours))
  return `${text} ${text === '1' ? 'hour' : 'hours'}`
}
