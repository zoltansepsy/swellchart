import type { QueryClient } from '@tanstack/react-query'

import type { Bar } from '@/features/chart/candles'
import { TF_SECONDS } from '@/features/chart/candles'
import { gapKeys } from '@/features/gaps/api'
import { ledgerQuery, type LedgerFilters, DEFAULT_LEDGER } from '@/features/gaps/ledger/model'
import { settingsKeys } from '@/features/settings/queries'
import type { Timeframe } from '@/lib/contract'
import type {
  CurvePoint,
  FillRate,
  Gap,
  GapPage,
  GapStats,
  GapStatsGroup,
  HorizonKey,
  Reconciliation,
  SeedRow,
  StatsKey,
  UnmatchedReason,
} from '@/lib/gaps'
import type { Pivot, PivotsResponse } from '@/lib/pivots'
import type { Split } from '@/features/gaps/stats/model'
import { statsQuery } from '@/features/gaps/stats/model'
import { analysisSettings, userDefaults } from '@/test/settingsFixtures'

export const AS_OF = '2026-12-21T14:05:00Z'
const BTC_CME = 'BTC@cme-continuous'

/** A tracked, open BTC CME session gap up, with its spot equivalent. */
export function fixtureGap(over: Partial<Gap> = {}): Gap {
  return {
    id: 1,
    instrument: BTC_CME,
    kind: 'cme_session',
    tier: 'primary',
    tf: null,
    source: 'computed',
    formed_at: '2026-12-14T23:01:00Z',
    direction: 'up',
    zone_low: 96_150,
    zone_high: 97_400,
    fill_target: 96_150,
    contract_symbol: 'BTCZ6',
    basis_at_formation: 160,
    status: 'open',
    fill_pct: 0,
    filled_at: null,
    max_excursion: 2_400,
    hidden: false,
    notes: null,
    tracked: true,
    size_pct: 0.013,
    size_bucket: 1,
    age_seconds: 7 * 86_400,
    time_to_fill_seconds: null,
    distance_pct: -0.0124,
    spot_equivalent: {
      approximate: true,
      fill_target: 95_980.4,
      zone_low: 95_980.4,
      zone_high: 97_230.4,
      basis: 169.6,
      basis_at: AS_OF,
      spot_instrument: 'BTCUSDT@binance-spot',
    },
    ...over,
  }
}

const DAY = 86_400
const day = (n: number) =>
  new Date(Date.parse('2026-12-21T00:00:00Z') - n * DAY * 1000).toISOString()

/** 24 gaps: five markets, the three CME kinds, every status, one untracked, plus two FVGs. */
export function ledgerGaps(): Gap[] {
  const base = (id: number, instrument: string, daysAgo: number, over: Partial<Gap> = {}): Gap =>
    fixtureGap({
      id,
      instrument,
      formed_at: day(daysAgo),
      age_seconds: daysAgo * DAY,
      spot_equivalent: null,
      contract_symbol: null,
      ...over,
    })
  const btc = (id: number, daysAgo: number, over: Partial<Gap> = {}) =>
    fixtureGap({ id, formed_at: day(daysAgo), age_seconds: daysAgo * DAY, ...over })
  const gaps: Gap[] = [
    btc(24, 2, { fill_target: 96_150, distance_pct: -0.0124, status: 'partial', fill_pct: 0.62 }),
    btc(23, 9, {
      fill_target: 99_800,
      distance_pct: 0.0283,
      direction: 'down',
      zone_low: 98_900,
      zone_high: 99_800,
      spot_equivalent: {
        ...fixtureGap().spot_equivalent!,
        fill_target: 99_630.4,
        zone_low: 98_730.4,
        zone_high: 99_630.4,
      },
    }),
    btc(22, 16, {
      fill_target: 104_500,
      distance_pct: 0.0762,
      direction: 'down',
      status: 'filled',
      fill_pct: 1,
      filled_at: day(11),
      time_to_fill_seconds: 5 * DAY,
      spot_equivalent: null,
    }),
    btc(21, 23, {
      kind: 'maintenance',
      fill_target: 94_900,
      distance_pct: -0.0251,
      spot_equivalent: {
        ...fixtureGap().spot_equivalent!,
        fill_target: 94_730.4,
        zone_low: 94_730.4,
        zone_high: 95_400.4,
      },
    }),
    btc(20, 30, {
      tracked: false,
      fill_pct: 0,
      status: 'open',
      distance_pct: null,
      fill_target: 92_000,
      spot_equivalent: null,
    }),
    btc(19, 44, {
      kind: 'maintenance',
      tier: 'minor',
      fill_target: 97_750,
      distance_pct: 0.0071,
      spot_equivalent: {
        ...fixtureGap().spot_equivalent!,
        fill_target: 97_580.4,
        zone_low: 97_580.4,
        zone_high: 97_700.4,
      },
    }),
    base(18, 'ES@cme-continuous', 3, {
      fill_target: 6_020.5,
      distance_pct: 0.0042,
      zone_low: 6_020.5,
      zone_high: 6_041,
      direction: 'down',
      size_pct: 0.0034,
      contract_symbol: 'ESH7',
    }),
    base(17, 'ES@cme-continuous', 10, {
      fill_target: 5_980,
      distance_pct: -0.0074,
      status: 'filled',
      fill_pct: 1,
      filled_at: day(8),
      time_to_fill_seconds: 2 * DAY,
    }),
    base(16, 'ES@cme-continuous', 17, {
      kind: 'maintenance',
      fill_target: 6_075.25,
      distance_pct: 0.0131,
      direction: 'down',
    }),
    base(15, 'NQ@cme-continuous', 4, {
      fill_target: 21_840,
      distance_pct: -0.0098,
      status: 'partial',
      fill_pct: 0.31,
      size_pct: 0.0061,
    }),
    base(14, 'NQ@cme-continuous', 11, {
      fill_target: 22_410,
      distance_pct: 0.0162,
      direction: 'down',
    }),
    base(13, 'NQ@cme-continuous', 24, {
      kind: 'maintenance',
      tier: 'minor',
      fill_target: 22_050.5,
      distance_pct: 0.0048,
    }),
    base(12, 'GC@cme-continuous', 5, {
      fill_target: 2_642.3,
      distance_pct: 0.0189,
      direction: 'down',
      size_pct: 0.0072,
    }),
    base(11, 'GC@cme-continuous', 12, {
      fill_target: 2_588.7,
      distance_pct: -0.0104,
      status: 'filled',
      fill_pct: 1,
      filled_at: day(9),
      time_to_fill_seconds: 3 * DAY,
    }),
    base(10, 'GC@cme-continuous', 33, {
      kind: 'maintenance',
      fill_target: 2_611.9,
      distance_pct: -0.0013,
    }),
    base(9, 'CL@cme-continuous', 6, {
      fill_target: 71.84,
      distance_pct: 0.0215,
      direction: 'down',
      size_pct: 0.0104,
    }),
    base(8, 'CL@cme-continuous', 13, {
      fill_target: 69.2,
      distance_pct: -0.0161,
      status: 'partial',
      fill_pct: 0.88,
    }),
    base(7, 'CL@cme-continuous', 27, {
      fill_target: 70.55,
      distance_pct: -0.0003,
      status: 'filled',
      fill_pct: 1,
      filled_at: day(20),
      time_to_fill_seconds: 7 * DAY,
    }),
    base(6, 'CL@cme-continuous', 40, {
      kind: 'maintenance',
      tier: 'minor',
      fill_target: 72.15,
      distance_pct: 0.0258,
      direction: 'down',
    }),
    btc(5, 60, {
      fill_target: 91_300,
      distance_pct: -0.0521,
      direction: 'up',
      size_pct: 0.021,
      spot_equivalent: {
        ...fixtureGap().spot_equivalent!,
        fill_target: 91_130.4,
        zone_low: 91_130.4,
        zone_high: 92_900.4,
      },
    }),
    btc(4, 80, {
      fill_target: 108_000,
      distance_pct: 0.1146,
      direction: 'down',
      status: 'filled',
      fill_pct: 1,
      filled_at: day(70),
      time_to_fill_seconds: 10 * DAY,
      spot_equivalent: null,
    }),
    base(3, 'ES@cme-continuous', 90, {
      fill_target: 5_840,
      distance_pct: -0.0301,
      size_pct: 0.0089,
    }),
    fixtureGap({
      id: 2,
      instrument: 'BTCUSDT@binance-spot',
      kind: 'fvg',
      tier: 'minor',
      tf: '1h',
      formed_at: day(1),
      age_seconds: DAY,
      direction: 'up',
      zone_low: 96_900,
      zone_high: 97_300,
      fill_target: 96_900,
      contract_symbol: null,
      basis_at_formation: null,
      spot_equivalent: null,
      size_pct: 0.0041,
      distance_pct: -0.0062,
      status: 'open',
    }),
    fixtureGap({
      id: 1,
      instrument: 'BTCUSDT@binance-spot',
      kind: 'fvg',
      tier: 'minor',
      tf: '4h',
      formed_at: day(3),
      age_seconds: 3 * DAY,
      direction: 'down',
      zone_low: 98_200,
      zone_high: 98_900,
      fill_target: 98_900,
      contract_symbol: null,
      basis_at_formation: null,
      spot_equivalent: null,
      size_pct: 0.0071,
      distance_pct: 0.0198,
      status: 'partial',
      fill_pct: 0.4,
    }),
  ]
  return gaps
}

export function gapPage(gaps: Gap[], over: Partial<GapPage> = {}): GapPage {
  return { as_of: AS_OF, total: gaps.length, has_more: false, gaps, prices: [], ...over }
}

/** The fixture gaps a filter set would return (the server's job in the real app). */
export function filterLedger(gaps: Gap[], filters: LedgerFilters, showMinor: boolean): Gap[] {
  const minor = filters.minor ?? showMinor
  return gaps.filter((g) => {
    if (filters.kind === 'fvg') {
      if (g.kind !== 'fvg') return false
      if (filters.fvgTf !== 'all' && g.tf !== filters.fvgTf) return false
    } else {
      if (g.kind === 'fvg') return false
      if (!minor && g.tier === 'minor') return false
    }
    if (filters.market !== 'all' && g.instrument !== filters.market) return false
    if (filters.status === 'open' && g.status === 'filled') return false
    if (filters.status === 'filled' && g.status !== 'filled') return false
    return true
  })
}

// Statistics ---------------------------------------------------------------------------------

const HORIZONS: [HorizonKey, number | null][] = [
  ['24h', DAY],
  ['7d', 7 * DAY],
  ['30d', 30 * DAY],
  ['90d', 90 * DAY],
  ['to_date', null],
]

function rates(values: (number | null)[], filled: number[], censored: number[], beyond: number[]) {
  return HORIZONS.map(([horizon, seconds], i): FillRate => ({
    horizon,
    seconds,
    rate: values[i] ?? null,
    filled: filled[i] ?? 0,
    censored: censored[i] ?? 0,
    beyond: beyond[i] ?? 0,
  }))
}

function curve(points: [number, number, number][]): CurvePoint[] {
  return points.map(([seconds, survival, at_risk]) => ({ seconds, survival, at_risk }))
}

const KEY: StatsKey = {
  instrument: BTC_CME,
  kind: 'cme_session',
  tier: 'primary',
  tf: null,
  direction: null,
  size_bucket: null,
}

function group(
  over: Partial<Omit<GapStatsGroup, 'key'>> & { key?: Partial<StatsKey> },
): GapStatsGroup {
  const { key, ...rest } = over
  return {
    key: { ...KEY, ...key },
    n: 412,
    filled: 351,
    open: 61,
    untracked: 0,
    median_seconds: 2.1 * DAY,
    rates: rates(
      [0.31, 0.62, 0.81, 0.9, 0.92],
      [128, 255, 334, 371, 351],
      [3, 8, 20, 38, 61],
      [281, 149, 58, 3, 0],
    ),
    curve: curve([
      [900, 0.99, 412],
      [3600, 0.94, 410],
      [3600, 0.9, 400],
      [DAY, 0.69, 380],
      [3 * DAY, 0.52, 260],
      [7 * DAY, 0.38, 150],
      [30 * DAY, 0.19, 58],
      [90 * DAY, 0.1, 10],
      [400 * DAY, 0.08, 3],
    ]),
    ...rest,
  }
}

/** Curves with ties, a censored tail, one null 90-day rate and 7 untracked gaps. */
export function fixtureStats(split: Split = 'none'): GapStats {
  const buckets = [
    { index: 0, low_pct: 0, high_pct: 0.005, label: 'under 0.5%' },
    { index: 1, low_pct: 0.005, high_pct: 0.015, label: '0.5% to 1.5%' },
    { index: 2, low_pct: 0.015, high_pct: null, label: 'over 1.5%' },
  ]
  const groups: GapStatsGroup[] =
    split === 'direction'
      ? [
          group({ key: { direction: 'up' }, n: 220, filled: 190, open: 30 }),
          group({
            key: { direction: 'down' },
            n: 192,
            filled: 161,
            open: 31,
            median_seconds: 3.4 * DAY,
            rates: rates(
              [0.22, 0.51, 0.74, null, 0.86],
              [60, 98, 140, 0, 161],
              [3, 9, 20, 31, 31],
              [129, 85, 32, 0, 0],
            ),
            curve: curve([
              [3600, 0.95, 192],
              [DAY, 0.78, 180],
              [7 * DAY, 0.49, 90],
              [30 * DAY, 0.26, 40],
              [200 * DAY, 0.14, 8],
            ]),
          }),
        ]
      : split === 'size'
        ? buckets.map((b, i) =>
            group({
              key: { size_bucket: b.index },
              n: 140 - i * 30,
              filled: 120 - i * 30,
              open: 20,
              median_seconds: (1.5 + i) * DAY,
              curve: curve([
                [3600, 0.95 - i * 0.03, 140],
                [DAY, 0.7 + i * 0.05, 120],
                [7 * DAY, 0.4 + i * 0.1, 70],
                [60 * DAY, 0.15 + i * 0.1, 20],
              ]),
            }),
          )
        : [group({ untracked: 7 })]
  return {
    as_of: AS_OF,
    group_by: ['instrument', 'kind', 'tier', 'tf'],
    size_buckets: buckets,
    tracked_until: [{ instrument: BTC_CME, tracked_until: '2026-12-21T14:00:00Z' }],
    untracked: 7,
    groups,
  }
}

// Reconciliation -----------------------------------------------------------------------------

const SEED_LEVELS: [string, number, 'open' | 'filled', boolean][] = [
  ['2018-12-17', 3_145, 'open', false],
  ['2019-05-13', 5_890, 'open', false],
  ['2020-03-16', 5_015, 'filled', true],
  ['2020-06-01', 9_450, 'open', false],
  ['2020-10-12', 11_250, 'open', false],
  ['2021-01-04', 29_700, 'filled', false],
  ['2021-05-24', 36_800, 'open', false],
  ['2021-11-22', 58_300, 'open', false],
  ['2022-06-13', 22_600, 'open', false],
  ['2022-12-26', 16_650, 'filled', false],
  ['2023-04-10', 28_150, 'open', false],
  ['2023-09-18', 26_900, 'open', false],
  ['2024-03-04', 61_200, 'open', false],
  ['2025-01-06', 94_800, 'open', false],
]

const REASONS: Record<number, UnmatchedReason> = {
  0: 'no_history',
  1: 'no_break',
  3: 'no_gap',
  4: 'outside_tolerance',
}

/** The 14 seed levels with every verdict: agree, disagree, no verdict and each unmatched reason. */
export function fixtureReconciliation(): Reconciliation {
  const rows: SeedRow[] = SEED_LEVELS.map(([date, level, listed, invalid], i) => {
    const reason = REASONS[i] ?? null
    const matched = reason === null
    const seed = { reopen_date: date, level, status_on_list: listed, marked_invalid: invalid }
    const weekStart = `${date}T00:00:00Z`
    const weekEnd = new Date(Date.parse(weekStart) + 7 * DAY * 1000).toISOString()
    const agrees = matched ? (i === 2 || i === 6 ? null : i % 3 !== 0) : null
    const explanation =
      reason === 'no_history'
        ? 'Our CME data starts after this reopen, so there is nothing to compare.'
        : reason === 'no_break'
          ? 'No weekend break shows in the data that week.'
          : reason === 'no_gap'
            ? 'The break left no gap that week.'
            : reason === 'outside_tolerance'
              ? 'The nearest computed gap is too far from the listed level.'
              : agrees === null
                ? 'The match has no fill state yet, so there is no verdict.'
                : agrees
                  ? 'The computed fill status agrees with the list.'
                  : 'The list says open, but the computed gap filled.'
    return {
      seed,
      seed_gap_id: 100 + i,
      week_start: weekStart,
      week_end: weekEnd,
      matched: matched
        ? {
            id: 200 + i,
            kind: 'cme_session',
            tier: 'primary',
            formed_at: weekStart,
            direction: 'up',
            zone_low: level - 40,
            zone_high: level + 100,
            fill_target: level - 12,
            contract_symbol: 'BTCZ6',
            status: agrees === false ? 'filled' : 'open',
            fill_pct: agrees === false ? 1 : 0,
            filled_at: agrees === false ? weekEnd : null,
            tracked: agrees !== null,
          }
        : null,
      distance_pct: matched ? -0.0021 : null,
      agrees,
      reason,
      explanation,
      hints: matched ? ['Check the contract roll.'] : ['Compare against the front-month contract.'],
    }
  })
  return {
    instrument: BTC_CME,
    tolerance_pct: 0.01,
    as_of: AS_OF,
    tracked_until: '2026-12-21T14:00:00Z',
    summary: {
      seeds: 14,
      matched: rows.filter((r) => r.matched).length,
      agree: rows.filter((r) => r.agrees === true).length,
      disagree: rows.filter((r) => r.agrees === false).length,
      no_verdict: rows.filter((r) => r.matched && r.agrees === null).length,
      unmatched: rows.filter((r) => !r.matched).length,
    },
    rows,
  }
}

// Seeding ------------------------------------------------------------------------------------

interface SeedOptions {
  gaps?: Gap[]
  filters?: LedgerFilters
  showMinor?: boolean
  stats?: GapStats
  reconciliation?: Reconciliation
  total?: number
}

/** Settings, the default ledger page, the default statistics and the reconciliation. */
export function seedGapQueries(client: QueryClient, opts: SeedOptions = {}): void {
  const { filters = DEFAULT_LEDGER, showMinor = false } = opts
  const all = opts.gaps ?? ledgerGaps()
  client.setQueryData(settingsKeys.mine, {
    ...userDefaults,
    display: { ...userDefaults.display, show_minor_gaps: showMinor },
  })
  client.setQueryData(settingsKeys.analysis, analysisSettings)
  const shown = filterLedger(all, filters, showMinor)
  client.setQueryData(
    gapKeys.list(ledgerQuery(filters, showMinor)),
    gapPage(shown, {
      total: opts.total ?? shown.length,
      // The price each market's distances are measured from, a minute before the answer.
      prices: [...new Set(shown.map((g) => g.instrument))].map((instrument) => ({
        instrument,
        price: 97_000,
        price_at: '2026-12-21T14:04:00Z',
        basis: null,
      })),
    }),
  )
  client.setQueryData(
    gapKeys.stats(
      statsQuery(
        BTC_CME,
        {
          id: 'session',
          label: 'Weekend & holiday gaps',
          kind: 'cme_session',
          tier: 'primary',
          tf: null,
        },
        'none',
      ),
    ),
    opts.stats ?? fixtureStats('none'),
  )
  client.setQueryData(gapKeys.reconciliation, opts.reconciliation ?? fixtureReconciliation())
}

// Chart --------------------------------------------------------------------------------------

/**
 * Gaps placed every 40 bars back from the newest, each with a 0.8–2.2% zone. Fill state comes from scanning the later
 * bars. The spot equivalent is the CME level minus `spotBasis`.
 */
export function chartGapFixtures(o: {
  bars: readonly Bar[]
  tf: Timeframe
  cmeKey?: string
  spotBasis?: number
  count?: number
  fvgCount?: number
}): { cme: Gap[]; fvgs: Gap[] } {
  const { bars, tf, cmeKey = BTC_CME, spotBasis = 170 } = o
  const count = o.count ?? 8
  const fvgCount = o.fvgCount ?? 10
  const step = TF_SECONDS[tf]
  const cme: Gap[] = []
  const fvgs: Gap[] = []
  const last = bars.at(-1)
  if (!last) return { cme, fvgs }
  const scan = (from: number, target: number, up: boolean) => {
    let peak = 0
    for (let j = from + 1; j < bars.length; j++) {
      const b = bars[j]!
      if (up ? b.low <= target : b.high >= target) return { filledAt: b.time as number, pct: 1 }
      peak = Math.max(peak, 0)
    }
    return { filledAt: null, pct: peak }
  }
  for (let n = 0; n < count; n++) {
    const i = bars.length - 4 - n * 40
    if (i < 1) break
    const bar = bars[i]!
    const up = n % 2 === 0
    const zoneSize = bar.close * (0.008 + ((n * 37) % 8) / 500)
    const target = up ? bar.close - zoneSize : bar.close + zoneSize
    const low = Math.min(target, bar.close)
    const high = Math.max(target, bar.close)
    const result = scan(i, target, up)
    const open = result.filledAt === null
    // Partial fill: how far the later bars reached into the zone.
    let reach = 0
    if (open) {
      for (let j = i + 1; j < bars.length; j++) {
        const b = bars[j]!
        reach = Math.max(
          reach,
          up ? Math.max(0, bar.close - b.low) : Math.max(0, b.high - bar.close),
        )
      }
    }
    const fill = open ? Math.min(0.95, reach / zoneSize) : 1
    const approx = cmeKey === BTC_CME
    cme.push(
      fixtureGap({
        id: 1000 + n,
        instrument: cmeKey,
        formed_at: new Date(bar.time * 1000).toISOString(),
        direction: up ? 'up' : 'down',
        zone_low: low,
        zone_high: high,
        fill_target: Math.round(target * 100) / 100,
        status: open ? (fill > 0 ? 'partial' : 'open') : 'filled',
        fill_pct: fill,
        filled_at: result.filledAt === null ? null : new Date(result.filledAt * 1000).toISOString(),
        age_seconds: (last.time - bar.time) as number,
        time_to_fill_seconds: result.filledAt === null ? null : result.filledAt - bar.time,
        distance_pct: (target - last.close) / last.close,
        spot_equivalent: approx
          ? {
              approximate: true,
              fill_target: Math.round((target - spotBasis) * 100) / 100,
              zone_low: low - spotBasis,
              zone_high: high - spotBasis,
              basis: spotBasis,
              basis_at: AS_OF,
              spot_instrument: 'BTCUSDT@binance-spot',
            }
          : null,
      }),
    )
  }
  for (let n = 0; n < fvgCount; n++) {
    const i = bars.length - 4 - n * 12
    if (i < 1) break
    const bar = bars[i]!
    const up = n % 3 !== 0
    const mid = bar.close
    const half = mid * (0.0015 + ((n * 13) % 5) / 2000)
    fvgs.push(
      fixtureGap({
        id: 5000 + n,
        instrument: 'BTCUSDT@binance-spot',
        kind: 'fvg',
        tier: 'minor',
        tf,
        formed_at: new Date((bar.time + 2 * step) * 1000).toISOString(),
        direction: up ? 'up' : 'down',
        zone_low: mid - half,
        zone_high: mid + half,
        fill_target: up ? mid - half : mid + half,
        contract_symbol: null,
        basis_at_formation: null,
        spot_equivalent: null,
        status: n % 4 === 0 ? 'partial' : 'open',
        fill_pct: n % 4 === 0 ? 0.35 : 0,
        distance_pct: (mid - last.close) / last.close,
      }),
    )
  }
  return { cme, fvgs }
}

const PIVOT_THRESHOLD: Record<Timeframe, number> = {
  '15m': 0.012,
  '1h': 0.02,
  '4h': 0.035,
  '1d': 0.06,
  '1w': 0.12,
}

/** A percent zigzag over the bars; the last mark is provisional. */
export function fixturePivots(
  bars: readonly Bar[],
  tf: Timeframe,
  threshold: number = PIVOT_THRESHOLD[tf],
): PivotsResponse {
  const pivots: Pivot[] = []
  const first = bars[0]
  if (first) {
    let dir: 'up' | 'down' | null = null
    let extreme = { time: first.time as number, price: first.close }
    const push = (kind: 'H' | 'L', e: { time: number; price: number }, provisional: boolean) =>
      pivots.push({
        ts: new Date(e.time * 1000).toISOString(),
        price: e.price,
        kind,
        confirmed_at: provisional
          ? null
          : new Date(e.time * 1000 + TF_SECONDS[tf] * 1000).toISOString(),
        provisional,
      })
    for (const b of bars) {
      if (dir === null) {
        if (b.high >= extreme.price * (1 + threshold)) dir = 'up'
        else if (b.low <= extreme.price * (1 - threshold)) dir = 'down'
        if (dir === 'up') extreme = { time: b.time, price: b.high }
        if (dir === 'down') extreme = { time: b.time, price: b.low }
        continue
      }
      if (dir === 'up') {
        if (b.high > extreme.price) extreme = { time: b.time, price: b.high }
        else if (b.low <= extreme.price * (1 - threshold)) {
          push('H', extreme, false)
          dir = 'down'
          extreme = { time: b.time, price: b.low }
        }
      } else if (b.low < extreme.price) extreme = { time: b.time, price: b.low }
      else if (b.high >= extreme.price * (1 + threshold)) {
        push('L', extreme, false)
        dir = 'up'
        extreme = { time: b.time, price: b.high }
      }
    }
    if (dir) push(dir === 'up' ? 'H' : 'L', extreme, true)
  }
  const level = (sensitivity: 'coarse' | 'medium' | 'fine') => ({
    sensitivity,
    threshold: `${(threshold * 100).toFixed(1)}%`,
    degree: 'Minor' as const,
    scale: 'log' as const,
    last_bar: bars.at(-1) ? new Date(bars.at(-1)!.time * 1000).toISOString() : null,
    pivots,
    has_more: false,
  })
  return { instrument: 'BTCUSDT@binance-spot', tf, as_of: null, levels: [level('medium')] }
}
