/** Backtests for stories and tests, dated around the screenshots' clock (21 Dec 2026, 15:00 UTC). */
import type { QueryClient } from '@tanstack/react-query'

import { backtestKeys } from '@/features/backtests/api'
import { settingsKeys } from '@/features/settings/queries'
import type {
  Backtest,
  BacktestEstimate,
  BacktestReport,
  BacktestSummary,
  Chunk,
  CurveTrades,
  PlanStats,
  RangeIn,
  ScenarioStats,
} from '@/lib/backtests'
import type { Reliability } from '@/lib/calibration'
import type { Timeframe } from '@/lib/contract'
import type { SetupType } from '@/lib/plans'
import { analysisSettings, seedSettings } from '@/test/settingsFixtures'

export const NOW = Date.parse('2026-12-21T15:00:00Z')
const DAY = 86_400_000

/** The same numbers on every run. */
function random(seed: number) {
  let state = seed
  return () => {
    state = (state * 48271) % 2147483647
    return state / 2147483647
  }
}

const SETUPS: SetupType[] = ['wave_3', 'wave_5', 'wave_c', 'end_of_correction', 'triangle_thrust']

export function fixtureCurve(
  start: string,
  end: string,
  count: number,
  timeframes: Timeframe[] = ['1h', '4h', '1d'],
  proxyUntil?: string,
  seed = 7,
): CurveTrades {
  const next = random(seed)
  const from = Date.parse(start)
  const span = Date.parse(end) - from
  const out: CurveTrades = { exit_at: [], r: [], setup_type: [], timeframe: [], proxy: [] }
  for (let i = 0; i < count; i++) {
    const t = from + Math.floor(((i + next() * 0.9) / count) * (span - DAY))
    out.exit_at.push(Math.floor(t / 1000))
    out.r.push(next() < 0.42 ? Math.round((1.4 + next() * 1.8) * 100) / 100 : -1.07)
    out.setup_type.push(SETUPS[Math.floor(next() * SETUPS.length)]!)
    out.timeframe.push(timeframes[Math.floor(next() * timeframes.length)]!)
    out.proxy.push(proxyUntil !== undefined && t < Date.parse(proxyUntil))
  }
  return out
}

export function fixtureStats(rs: number[], extra: Partial<PlanStats> = {}): PlanStats {
  const wins = rs.filter((r) => r > 0)
  const losses = rs.filter((r) => r <= 0)
  const total = rs.reduce((a, b) => a + b, 0)
  let peak = 0
  let drop = 0
  let running = 0
  for (const r of rs) {
    running += r
    peak = Math.max(peak, running)
    drop = Math.max(drop, peak - running)
  }
  const mean = (v: number[]) => (v.length ? v.reduce((a, b) => a + b, 0) / v.length : null)
  const plans = rs.length + Math.round(rs.length * 0.6)
  return {
    plans,
    plans_per_month: plans / 96,
    filled: rs.length,
    closed: rs.length,
    open: 0,
    expired: Math.round(rs.length * 0.4),
    missed: Math.round(rs.length * 0.2),
    unknown: 0,
    wins: wins.length,
    losses: losses.length,
    win_rate: rs.length ? wins.length / rs.length : null,
    avg_r: mean(rs),
    avg_win_r: mean(wins),
    avg_loss_r: mean(losses),
    expectancy_r: plans ? total / plans : null,
    total_r: total,
    max_drawdown_r: drop,
    avg_hours_in_trade: rs.length ? 42 : null,
    median_hours_in_trade: rs.length ? 31 : null,
    pnl_usd: total * 100,
    ...extra,
  }
}

function group<K extends string>(curve: CurveTrades, keys: K[], of: (i: number) => K) {
  return Object.fromEntries(
    keys
      .map((k) => [k, curve.r.filter((_, i) => of(i) === k)] as const)
      .filter(([, rs]) => rs.length)
      .map(([k, rs]) => [k, fixtureStats(rs)]),
  ) as Record<K, PlanStats>
}

const BUCKETS = ['<0.05', '0.05-0.06', '0.06-0.07', '0.07-0.08', '0.08-0.1', '0.1-0.15', '>=0.15']

function countStats(n: number, hit: number): ScenarioStats {
  const resolved = Math.round(n * 0.94)
  return {
    scenarios: n,
    resolved,
    unresolved: n - resolved,
    invalidated: Math.round(resolved * 0.55),
    target_first: Math.round(resolved * hit),
    share_invalidated: resolved ? 0.55 : null,
    share_target_first: resolved ? hit : null,
    superseded: Math.round(n * 0.3),
    dropped: Math.round(n * 0.2),
    neither: Math.round(resolved * 0.12),
  }
}

export function fixtureReliability(
  n: number,
  excluded: Record<string, number>,
  { from = 0.04, width = 0.02 } = {},
): Reliability {
  const edges = Array.from({ length: 7 }, (_, i) => Number((from + i * width).toFixed(2)))
  const weights = [0.24, 0.22, 0.2, 0.14, 0.1, 0.06, 0.04]
  const rates = [0.28, 0.33, 0.39, 0.44, 0.5, 0.52, 0.6]
  const bins = edges.map((low, i) => {
    const count = Math.max(1, Math.round(n * weights[i]!))
    const rate = rates[i]!
    const half = 1.96 * Math.sqrt((rate * (1 - rate)) / count)
    return {
      low,
      high: Number((low + width).toFixed(2)),
      n: count,
      hits: Math.round(count * rate),
      mean_confidence: low + 0.4 * width,
      rate,
      ci_low: Math.max(0, rate - half),
      ci_high: Math.min(1, rate + half),
    }
  })
  return {
    n,
    hits: Math.round(n * 0.38),
    proxies: 0,
    excluded,
    bins: n ? bins : [],
    by_timeframe: n ? { '1h': bins, '4h': bins.slice(1, 5) } : {},
  }
}

interface ReportOptions {
  start: string
  end: string
  curve: CurveTrades
  timeframes: Timeframe[]
  years: number[]
  proxyUntil?: string | null
  trimReason?: string | null
  counts: number
}

function fixtureReportFor({
  start,
  end,
  curve,
  timeframes,
  years,
  proxyUntil = null,
  trimReason = null,
  counts,
}: ReportOptions): BacktestReport {
  const all = fixtureStats(curve.r)
  // No plan is made below the default minimum, so none is in the first group.
  const bucket = (i: number) => BUCKETS[1 + ((i * 7) % 5)]!
  const bySetup = group(curve, SETUPS, (i) => curve.setup_type[i]!)
  return {
    version: 3,
    engine_version: '0.5.0',
    instrument: 'BTCUSDT@binance-spot',
    plan_instrument: 'BTCUSDT@bybit-perp',
    range: { start, end, months: 12 * years.length, covered_days: 365 * years.length },
    requested: { start: '2018-01-01', end },
    trim_reason: trimReason,
    coverage: years.map((year) => ({
      year,
      months_in_range: 12,
      months_with_data: year === 2019 ? 10 : 12,
      missing_months: year === 2019 ? ['2019-05', '2019-06'] : [],
      covered_days: 365,
      missing_minutes: (year === 2019 ? { 'BTCUSDT@binance-spot': 87_840 } : {}) as Record<
        string,
        number
      >,
      closes: 11_000,
      closes_without_basis: year === 2019 ? 180 : 0,
    })),
    warnings: trimReason
      ? [trimReason]
      : ['No 1m data for 2019-05, 2019-06: no plan could be made or simulated there.'],
    equity_usd: 10_000,
    costs: { fee_per_side: 0.0005, slippage: 0.0002 },
    confidence_buckets: [0.05, 0.06, 0.07, 0.08, 0.1, 0.15],
    setups: {
      // Without a plan none can block another.
      ...(curve.r.length ? { planned: all.plans, same_trade: Math.round(counts * 0.05) } : {}),
      reward_to_risk: Math.round(counts * 0.3),
      opposing: Math.round(counts * 0.07),
      confidence: Math.round(counts * 0.02),
      stop_invalid: 3,
      stop_side: 1,
      no_targets: 2,
      no_basis: 2,
    },
    proxy_until: proxyUntil,
    plans: {
      all,
      by_setup: bySetup,
      by_setup_and_confidence: Object.fromEntries(
        SETUPS.filter((s) => bySetup[s]).map((s) => [
          s,
          group(curve, BUCKETS, (i) => (curve.setup_type[i] === s ? bucket(i) : 'none')),
        ]),
      ),
      by_timeframe: group(curve, timeframes, (i) => curve.timeframe[i]!),
      by_confidence: group(curve, BUCKETS, bucket),
      proxy: fixtureStats(curve.r.filter((_, i) => curve.proxy[i])),
    },
    scenarios: {
      all: countStats(counts, 0.38),
      by_timeframe: Object.fromEntries(
        timeframes.map((tf, i) => [tf, countStats(Math.round(counts / (i + 2)), 0.34 + i * 0.03)]),
      ),
      by_confidence: Object.fromEntries(
        BUCKETS.slice(0, 5).map((b, i) => [b, countStats(Math.round(counts / 5), 0.28 + i * 0.06)]),
      ),
      by_timeframe_and_confidence: {},
    },
    chunks: [],
    calibration: {
      counts: fixtureReliability(Math.round(counts * 0.8), {
        no_open_target: Math.round(counts * 0.1),
        target_before_shown: 12,
        unresolved: Math.round(counts * 0.04),
      }),
      plans: fixtureReliability(all.closed, { expired: all.expired, missed: all.missed }),
    },
  }
}

const YEARS = [2018, 2019, 2020, 2021, 2022, 2023, 2024, 2025, 2026]

export const fullCurve = () =>
  fixtureCurve('2018-01-01', '2026-12-21', 640, ['1h', '4h', '1d'], '2020-03-25')
export const fullReport = () =>
  fixtureReportFor({
    start: '2018-01-01',
    end: '2026-12-21',
    curve: fullCurve(),
    timeframes: ['1h', '4h', '1d', '1w'],
    years: YEARS,
    proxyUntil: '2020-03-25T00:00:00Z',
    counts: 4200,
  })

/** What today's production would give: thin, trimmed and all in the test years. */
export const oneYearCurve = () =>
  fixtureCurve('2025-12-22', '2026-12-21', 22, ['1h', '4h'], undefined, 11)
export const TRIM_REASON =
  'Trimmed to 2025-12-22 to 2026-12-21: outside that there is no 1m price data for BTCUSDT@binance-spot and BTCUSDT@bybit-perp, so no plan could be made or simulated.'
export const oneYearReport = () =>
  fixtureReportFor({
    start: '2025-12-22',
    end: '2026-12-21',
    curve: oneYearCurve(),
    timeframes: ['1h', '4h', '1d', '1w'],
    years: [2026],
    trimReason: TRIM_REASON,
    counts: 310,
  })

export const emptyCurve = (): CurveTrades => ({
  exit_at: [],
  r: [],
  setup_type: [],
  timeframe: [],
  proxy: [],
})
export const noPlansReport = () => {
  const report = fixtureReportFor({
    start: '2025-12-22',
    end: '2026-12-21',
    curve: emptyCurve(),
    timeframes: ['1h', '4h'],
    years: [2026],
    counts: 90,
  })
  return { ...report, warnings: [] }
}
export const versionOneReport = (): BacktestReport => ({
  ...oneYearReport(),
  version: 1,
  engine_version: '0.4.0',
  setups: undefined,
  calibration: null,
})

export function fixtureChunks(done: number, total = 9, running = 0.4): Chunk[] {
  return Array.from({ length: total }, (_, i) => {
    const year = 2018 + i
    const newest = total - 1 - i
    const status = newest < done ? 'succeeded' : newest < done + 4 ? 'running' : 'pending'
    return {
      year,
      status,
      progress: status === 'succeeded' ? 1 : status === 'running' ? running : 0,
      error: null,
      started_at: status === 'pending' ? null : '2026-12-20T14:05:00Z',
      finished_at: status === 'succeeded' ? '2026-12-21T03:12:00Z' : null,
    }
  })
}

export function fixtureSummary(over: Partial<BacktestSummary> = {}): BacktestSummary {
  return {
    id: 7,
    status: 'succeeded',
    instrument: 'BTCUSDT@binance-spot',
    plan_instrument: 'BTCUSDT@bybit-perp',
    start: '2018-01-01',
    end: '2026-12-21',
    requested_start: '2018-01-01',
    requested_end: '2026-12-21',
    trim_reason: null,
    timeframes: null,
    estimated_seconds: 21_600,
    equity_usd: 10_000,
    progress: 1,
    chunks_total: 9,
    chunks_done: 9,
    error: null,
    created_at: '2026-12-20T13:55:00Z',
    started_at: '2026-12-20T14:05:00Z',
    finished_at: '2026-12-20T20:41:00Z',
    ...over,
  }
}

export function fixtureRun(over: Partial<Backtest> = {}): Backtest {
  return {
    ...fixtureSummary(),
    timeframes: ['1w', '1d', '4h', '1h'],
    chunks: fixtureChunks(9),
    report: fullReport(),
    detail: null,
    ...over,
  }
}

export const queuedRun = (over: Partial<Backtest> = {}) =>
  fixtureRun({
    id: 8,
    status: 'queued',
    progress: 0,
    chunks_total: 0,
    chunks_done: 0,
    chunks: [],
    report: null,
    created_at: '2026-12-21T14:52:00Z',
    started_at: null,
    finished_at: null,
    ...over,
  })

export const runningRun = (over: Partial<Backtest> = {}) =>
  fixtureRun({
    id: 8,
    status: 'running',
    progress: 0.4,
    chunks_done: 2,
    chunks: fixtureChunks(2),
    report: null,
    started_at: '2026-12-21T10:00:00Z',
    finished_at: null,
    ...over,
  })

/** A run that has ended leaves no year running. */
const stopped = (chunks: Chunk[]) =>
  chunks.map((c) =>
    c.status === 'running'
      ? { ...c, status: 'pending' as const, progress: 0, started_at: null }
      : c,
  )

export const failedRun = () => {
  const chunks = stopped(fixtureChunks(6))
  chunks[2] = { ...chunks[2]!, status: 'failed', error: 'The year ran out of memory (2,900 MB).' }
  return fixtureRun({
    id: 8,
    status: 'failed',
    error: '2020: The year ran out of memory (2,900 MB).',
    progress: 0.7,
    chunks_done: 6,
    chunks,
    report: null,
  })
}

export const cancelledRun = () =>
  fixtureRun({
    id: 8,
    status: 'cancelled',
    progress: 0.3,
    chunks_done: 2,
    chunks: stopped(fixtureChunks(2)),
    report: null,
  })

export const runList = (): BacktestSummary[] => [
  fixtureSummary({
    id: 9,
    status: 'queued',
    progress: 0,
    chunks_total: 0,
    chunks_done: 0,
    started_at: null,
    finished_at: null,
  }),
  fixtureSummary({ id: 7 }),
  fixtureSummary({
    id: 6,
    status: 'failed',
    progress: 0.7,
    chunks_done: 6,
    start: '2025-12-22',
    error: 'boom',
  }),
  fixtureSummary({ id: 5, status: 'cancelled', progress: 0.2, chunks_done: 2 }),
]

export const finishedRuns = () => runList().filter((r) => r.status !== 'queued')

export function fixtureEstimate(over: Partial<BacktestEstimate> = {}): BacktestEstimate {
  const per: [Timeframe, number, number][] = [
    ['1w', 60, 200],
    ['1d', 300, 1000],
    ['4h', 1500, 5000],
    ['1h', 5400, 18_000],
    ['15m', 39_000, 130_000],
  ]
  return {
    instrument: 'BTCUSDT@binance-spot',
    plan_instrument: 'BTCUSDT@bybit-perp',
    start: '2018-01-01',
    end: '2026-12-21',
    requested_start: '2018-01-01',
    requested_end: '2026-12-21',
    trim_reason: null,
    years: 9,
    workers: 4,
    service_seen: true,
    timeframes: per.map(([timeframe, seconds, cpu_seconds]) => ({
      timeframe,
      seconds,
      cpu_seconds,
    })),
    ...over,
  }
}

export const trimmedEstimate = () =>
  fixtureEstimate({
    start: '2025-12-22',
    trim_reason: TRIM_REASON,
    years: 2,
    service_seen: false,
  })

/** The range the form asks an estimate for when it opens at `now`. */
export function defaultRange(now = NOW): RangeIn {
  return { start: '2018-01-01', end: new Date(now).toISOString().slice(0, 10) }
}

interface SeedOptions {
  role?: 'admin' | 'trader'
  runs?: BacktestSummary[]
  run?: Backtest
  curve?: CurveTrades
  estimate?: BacktestEstimate
}

export function seedBacktests(
  client: QueryClient,
  { role = 'trader', runs, run, curve, estimate }: SeedOptions = {},
) {
  seedSettings(client, { role })
  // Every member reads the shared settings.
  client.setQueryData(settingsKeys.analysis, analysisSettings)
  if (runs) client.setQueryData(backtestKeys.list, runs)
  if (run) client.setQueryData(backtestKeys.run(run.id), run)
  if (run && curve) client.setQueryData(backtestKeys.curve(run.id), curve)
  if (estimate) {
    // The screenshots' clock, and the real one of a browsed Storybook.
    for (const now of [NOW, Date.now()]) {
      client.setQueryData(backtestKeys.estimate(defaultRange(now)), estimate)
    }
  }
}
