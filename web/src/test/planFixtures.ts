import type { QueryClient } from '@tanstack/react-query'

import { TF_SECONDS, type Bar } from '@/features/chart/candles'
import { planKeys } from '@/features/plans/api'
import { inFilter, PLAN_FILTERS, planListQuery } from '@/features/plans/filters'
import type { Timeframe } from '@/lib/contract'
import type {
  Journal,
  LinePoint,
  Plan,
  PlanPosition,
  PlanTarget,
  Portfolio,
  PricePair,
} from '@/lib/plans'
import { ago } from '@/test/accountFixtures'

/** Perpetual minus spot in every fixture. */
const BASIS = 67.65
const round = (n: number) => Math.round(n * 100) / 100
export const pair = (perp: number, basis = BASIS): PricePair => ({
  perp,
  spot: round(perp - basis),
})

function target(
  low: number,
  high: number,
  basisLabel: string,
  rr: number,
  confluence: string[] = [],
  basis = BASIS,
): PlanTarget {
  return {
    zone: [low, high],
    zone_spot: [round(low - basis), round(high - basis)],
    basis: [basisLabel],
    strength: 0.7,
    confluence,
    reward_to_risk: rr,
  }
}

const NOTE = 'Analysis, not advice: Swellchart suggests and never places orders.'
const hints = (extreme: string) => [
  'Take 30–50% at the first target and move the stop to break-even.',
  `Trail the stop behind the lower-degree wave 4 ${extreme}.`,
]

/** A proposed long (wave 3 after wave 2 on 1h): the liquidation is far off the ruler's scale. */
export function fixturePlan(over: Partial<Plan> = {}): Plan {
  return {
    id: 101,
    status: 'proposed',
    instrument: 'BTCUSDT@bybit-perp',
    analysis_instrument: 'BTCUSDT@binance-spot',
    timeframe: '1h',
    scenario: {
      scenario_id: 'scn-1',
      as_of: '2026-12-21T13:00:00Z',
      timeframe: '1h',
      degree: 'Minor',
      pattern: 'impulse',
      direction: 'up',
      position: 'wave 2 in progress',
      rank: 1,
      relative_confidence: 0.41,
    },
    setup_type: 'wave_3',
    side: 'long',
    counter_trend: false,
    entry: {
      kind: 'limit',
      price: pair(96_980),
      zone: [pair(95_950), pair(97_640)],
      rule: 'Buy limit at the 0.618 retracement of wave 1 (zone 0.5–0.786)',
    },
    stop: { price: pair(94_950), invalidation: pair(95_120), rule: 'start of wave 1' },
    targets: [
      target(101_200, 101_900, '3 = 1 × 1', 2.03),
      target(104_600, 105_400, '3 = 1.618 × 1', 3.71, ['4h target zone']),
      target(109_900, 110_800, '3 = 2.618 × 1', 6.31),
    ],
    reward_to_risk: 2.03,
    basis: BASIS,
    basis_at: '2026-12-21T12:59:00Z',
    sizing: {
      qty: 0.047,
      notional_usd: 4558.06,
      leverage: 3,
      margin_usd: 1519.35,
      margin_budget_usd: 2000,
      liquidation_price: 65_138.6,
      maintenance_margin_rate: 0.005,
      risk_tier: 1,
      risk_usd: 99.82,
      risk_pct: 0.009982,
      requested_risk_pct: 0.01,
      equity_usd: 10_000,
      fees_usd: 5.01,
      funding_rate: 0.0001,
      funding_interval_hours: 8,
      holding_hours: 72,
      funding_estimate_usd: 4.1,
      limits: [],
    },
    warnings: [],
    hints: hints('lows'),
    note: NOTE,
    as_of: '2026-12-21T13:00:00Z',
    created_at: '2026-12-21T13:00:05Z',
    // 18 hourly bars after the screenshot tests' fixed 15:00.
    expires_at: '2026-12-22T09:00:00Z',
    armed_at: null,
    status_changed_at: null,
    status_reason: null,
    journal: [],
    ...over,
  }
}

/** An armed counter-trend short with warnings: a close liquidation, drawn to scale. */
export function fixtureShortPlan(over: Partial<Plan> = {}): Plan {
  const base = fixturePlan()
  return {
    ...base,
    id: 102,
    status: 'armed',
    setup_type: 'wave_c',
    side: 'short',
    counter_trend: true,
    scenario: {
      ...base.scenario,
      scenario_id: 'scn-2',
      pattern: 'zigzag',
      direction: 'down',
      position: 'wave B in progress',
      rank: 2,
      relative_confidence: 0.28,
    },
    entry: {
      kind: 'stop',
      price: pair(97_450),
      zone: null,
      rule: 'Sell stop on the break of wave B’s low',
    },
    stop: { price: pair(99_120), invalidation: pair(98_980), rule: 'end of wave B' },
    targets: [
      target(93_700, 94_300, 'C = 1 × A', 2.1),
      target(91_200, 91_900, 'C = 1.618 × A', 3.4),
    ],
    reward_to_risk: 2.1,
    sizing: {
      ...base.sizing,
      qty: 0.055,
      notional_usd: 5359.75,
      leverage: 24,
      margin_usd: 223.32,
      liquidation_price: 101_050,
    },
    warnings: [
      {
        code: 'conflicting_timeframe',
        message: '4h counts an impulse up while 1h counts a correction down',
      },
      {
        code: 'counter_trend',
        message: 'Against the 1d count scn-9 (impulse, confidence 0.44), which implies up',
      },
      {
        code: 'gap_beyond_invalidation',
        message:
          "Open CME gap at 99,900.0 on the perpetual (approximate), 0.9% beyond the stop's level 99,047.6",
      },
    ],
    hints: hints('highs'),
    armed_at: '2026-12-21T14:00:00Z',
    status_changed_at: '2026-12-21T14:00:00Z',
    ...over,
  }
}

const entry = (id: number, created_at: string, over: Partial<Journal> = {}): Journal => ({
  id,
  taken: true,
  fill_price: null,
  exit_price: null,
  notes: null,
  created_at,
  ...over,
})

export function fixtureTakenPlan(over: Partial<Plan> = {}): Plan {
  return fixturePlan({
    id: 103,
    status: 'taken',
    status_changed_at: '2026-12-21T14:05:00Z',
    status_reason: 'journal',
    armed_at: '2026-12-21T14:00:00Z',
    journal: [
      entry(1, '2026-12-21T14:05:00Z', { fill_price: 96_940 }),
      entry(2, '2026-12-21T14:30:00Z', { notes: 'Filled in one go; stop is in.' }),
    ],
    ...over,
  })
}

export function fixtureClosedPlan(over: Partial<Plan> = {}): Plan {
  return fixturePlan({
    id: 104,
    status: 'closed',
    status_changed_at: '2026-12-21T14:40:00Z',
    status_reason: 'journal',
    journal: [
      entry(3, '2026-12-21T13:20:00Z', { fill_price: 96_940 }),
      entry(4, '2026-12-21T13:50:00Z', { notes: 'Moved the stop to break-even.' }),
      entry(5, '2026-12-21T14:40:00Z', { exit_price: 101_350 }),
    ],
    ...over,
  })
}

export function fixtureExpiredPlan(over: Partial<Plan> = {}): Plan {
  return fixturePlan({
    id: 105,
    status: 'expired',
    status_changed_at: '2026-12-21T14:00:00Z',
    status_reason: 'bar limit reached',
    ...over,
  })
}

export function fixtureDismissedPlan(over: Partial<Plan> = {}): Plan {
  return fixturePlan({
    id: 106,
    status: 'dismissed',
    status_changed_at: '2026-12-21T13:30:00Z',
    status_reason: 'dismissed',
    ...over,
  })
}

export function fixtureReducedPlan(): Plan {
  const base = fixturePlan()
  return {
    ...base,
    id: 107,
    sizing: {
      ...base.sizing,
      limits: ['max_leverage'],
      requested_risk_pct: 0.01,
      risk_pct: 0.0062,
      risk_usd: 62,
    },
    warnings: [
      { code: 'risk_reduced', message: 'Risk reduced to 0.62% by your max leverage of 3×' },
    ],
  }
}

export function fixturePortfolio(over: Partial<Portfolio> = {}): Portfolio {
  return {
    equity_usd: 10_000,
    risk_usd: 200,
    risk_pct: 0.02,
    limit: 0.05,
    warning: null,
    ...over,
  }
}

/** The open position of the taken fixture plan: bigger than planned, with a full stop. */
export function planPosition(over: Partial<PlanPosition> = {}): PlanPosition {
  return {
    symbol: 'BTCUSDT',
    position_idx: 0,
    side: 'long',
    qty: 0.12,
    entry_price: 101_250,
    stop: 98_000,
    stop_covers_all: true,
    stop_differs: null,
    liq_price: 91_420,
    auto_add_margin: false,
    risk_usd: 212.2,
    risk_basis: 'stop',
    read_at: ago(2 * 60_000),
    old: false,
    shared_with: [],
    ...over,
  }
}

export const GUARD_PORTFOLIO = fixturePortfolio({
  risk_usd: 620,
  risk_pct: 0.062,
  warning: 'Armed and taken plans risk 6.2% of equity, above your 5% limit',
})

export const allPlans = (): Plan[] => [
  fixturePlan(),
  fixtureShortPlan(),
  fixtureTakenPlan(),
  fixtureClosedPlan(),
  fixtureExpiredPlan(),
  fixtureDismissedPlan(),
]

/** Answers every status filter's list and each plan's own query from the fixtures. */
export function seedPlanQueries(
  client: QueryClient,
  {
    plans = allPlans(),
    portfolio = fixturePortfolio(),
  }: { plans?: Plan[]; portfolio?: Portfolio } = {},
) {
  for (const { value } of PLAN_FILTERS) {
    client.setQueryData(planKeys.list(planListQuery(value)), {
      plans: plans.filter((p) => inFilter(value, p.status)),
      portfolio,
    })
  }
  for (const plan of plans) client.setQueryData(planKeys.one(String(plan.id)), plan)
}

/**
 * A long plan made 30 bars before the newest one, its levels around the last close, for the chart's
 * stories and tests.
 */
export function planFromBars(bars: readonly Bar[], tf: Timeframe, over: Partial<Plan> = {}): Plan {
  const base = fixturePlan()
  const made = bars[bars.length - 30]!
  const step = TF_SECONDS[tf]
  const asOf = made.time + step
  const basis = 60
  const E = round(bars.at(-1)!.close * 0.995)
  const iso = (s: number) => new Date(s * 1000).toISOString()
  const at = (f: number) => round(E * f)
  return {
    ...base,
    timeframe: tf,
    scenario: { ...base.scenario, timeframe: tf },
    entry: {
      ...base.entry,
      price: pair(E, basis),
      zone: [pair(at(0.99), basis), pair(at(1.008), basis)],
    },
    stop: {
      price: pair(at(0.98), basis),
      invalidation: pair(at(0.982), basis),
      rule: base.stop.rule,
    },
    targets: [
      target(at(1.035), at(1.042), '3 = 1 × 1', 2.03, [], basis),
      target(at(1.06), at(1.068), '3 = 1.618 × 1', 3.71, [], basis),
      target(at(1.1), at(1.11), '3 = 2.618 × 1', 6.31, [], basis),
    ],
    basis,
    sizing: { ...base.sizing, liquidation_price: at(0.7) },
    as_of: iso(asOf),
    created_at: iso(asOf),
    basis_at: iso(asOf),
    // Past the newest bar, as an open plan's is.
    expires_at: iso(asOf + 40 * step),
    ...over,
  }
}

/** A thrust plan's levels: `count` hourly (or `step`) bars from `from`, each `fall` lower. */
function levelsFrom(
  from: number,
  step: number,
  count: number,
  price: (i: number) => number,
  basis: number,
): LinePoint[] {
  return Array.from({ length: count }, (_, i) => ({
    at: new Date((from + i * step) * 1000).toISOString(),
    price: pair(price(i), basis),
  }))
}

/**
 * A proposed triangle thrust long on 1h, made at 13:00 and read at 15:00: its entry falls 40 an
 * hour along the B–D line, so the first level was 97,480 and the current one is 97,400.
 */
export function fixtureThrustPlan(over: Partial<Plan> = {}): Plan {
  const base = fixturePlan()
  const made = Date.parse('2026-12-21T13:00:00Z') / 1000
  return {
    ...base,
    id: 108,
    setup_type: 'triangle_thrust',
    scenario: {
      ...base.scenario,
      scenario_id: 'scn-3',
      pattern: 'contracting_triangle',
      direction: 'down',
      position: 'wave E complete',
    },
    entry: {
      kind: 'stop',
      price: pair(97_400),
      zone: null,
      rule: 'Buy stop one tick beyond the triangle’s B–D line, which moves every bar',
      line: {
        b: { at: '2026-12-19T09:00:00Z', price: pair(99_560) },
        d: { at: '2026-12-21T01:00:00Z', price: pair(97_960) },
        at: '2026-12-21T15:00:00Z',
        levels: levelsFrom(made, 3600, 20, (i) => 97_480 - 40 * i, BASIS),
      },
    },
    stop: { price: pair(95_900), invalidation: pair(95_996), rule: 'end of wave E' },
    targets: [target(102_000, 102_000, '1 × widest part of the triangle', 2.77)],
    reward_to_risk: 2.77,
    sizing: {
      ...base.sizing,
      qty: 0.058,
      notional_usd: 5649.2,
      leverage: 3,
      margin_usd: 1883.07,
      liquidation_price: 65_420.3,
      risk_usd: 93.72,
      risk_pct: 0.009372,
      fees_usd: 6.72,
    },
    hints: [
      'Until it fills, move the order to the new entry at every bar close. Size, stop and ' +
        'leverage stay the same.',
      ...hints('lows'),
    ],
    expires_at: '2026-12-22T09:00:00Z',
    ...over,
  }
}

/** The same, reached by the 14:00 bar: the level froze there. */
export function fixtureArmedThrustPlan(over: Partial<Plan> = {}): Plan {
  const base = fixtureThrustPlan()
  return fixtureThrustPlan({
    status: 'armed',
    armed_at: '2026-12-21T15:00:00Z',
    status_changed_at: '2026-12-21T15:00:00Z',
    entry: {
      ...base.entry,
      price: pair(97_440),
      line: { ...base.entry.line!, at: '2026-12-21T14:00:00Z' },
    },
    hints: hints('lows'),
    ...over,
  })
}

/**
 * A thrust plan made 30 bars before the newest one, its line passing through levels around the
 * last close, for the chart's stories and tests. A short is the long mirrored about its entry.
 */
export function thrustPlanFromBars(
  bars: readonly Bar[],
  tf: Timeframe,
  side: 'long' | 'short' = 'long',
): Plan {
  const step = TF_SECONDS[tf]
  const made = bars[bars.length - 30]!
  const asOf = made.time + step
  const basis = 60
  const dir = side === 'long' ? 1 : -1
  const E = round(bars.at(-1)!.close * (1 + dir * 0.004))
  // The line moves 0.03% of the price a bar, toward the stop; bar 29 after `asOf` is the newest.
  const level = (i: number) => round(E * (1 + dir * 0.0003 * (29 - i)))
  const point = (i: number) => ({
    at: new Date((asOf + i * step) * 1000).toISOString(),
    price: pair(level(i), basis),
  })
  const at = (f: number) => round(E * (1 + dir * f))
  const zoneTarget = at(0.045)
  const iso = (s: number) => new Date(s * 1000).toISOString()
  const base = fixtureThrustPlan()
  return {
    ...base,
    timeframe: tf,
    side,
    scenario: {
      ...base.scenario,
      timeframe: tf,
      direction: side === 'long' ? 'down' : 'up',
    },
    entry: {
      ...base.entry,
      price: pair(E, basis),
      line: {
        b: point(-60),
        d: point(-20),
        at: point(29).at,
        levels: levelsFrom(asOf, step, 40, level, basis),
      },
    },
    stop: {
      price: pair(at(-0.02), basis),
      invalidation: pair(at(-0.018), basis),
      rule: base.stop.rule,
    },
    targets: [target(zoneTarget, zoneTarget, '1 × widest part of the triangle', 2.1, [], basis)],
    basis,
    sizing: { ...base.sizing, liquidation_price: at(-0.3) },
    as_of: iso(asOf),
    created_at: iso(asOf),
    basis_at: iso(asOf),
    expires_at: iso(asOf + 40 * step),
  }
}
