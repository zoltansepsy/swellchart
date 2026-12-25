import type { QueryClient } from '@tanstack/react-query'

import type { Bar } from '@/features/chart/candles'
import { fixtureBars } from '@/test/candles'
import { TF_SECONDS } from '@/features/chart/candles'
import {
  scenarioKeys,
  type ScenarioDetail,
  type ScenarioEvent,
  type ScenarioList,
} from '@/features/scenarios/api'
import { queryKeys } from '@/lib/queryKeys'
import type {
  Degree,
  Pattern,
  Scenario,
  ScenarioStatus,
  TargetZone,
  Timeframe,
  Wave,
  TimeWindow,
} from '@/lib/contract'

const DEGREE: Record<Timeframe, Degree> = {
  '15m': 'Minuette',
  '1h': 'Minute',
  '4h': 'Minor',
  '1d': 'Intermediate',
  '1w': 'Primary',
}

/** The percent move that makes a swing, per timeframe. */
const THRESHOLD: Record<Timeframe, number> = {
  '15m': 0.012,
  '1h': 0.02,
  '4h': 0.035,
  '1d': 0.06,
  '1w': 0.12,
}

interface Pivot {
  time: number
  price: number
}

/** A simple percent zigzag over the non-spike highs and lows; the last pivot is the latest extreme. */
export function fixturePivots(bars: readonly Bar[], tf: Timeframe): Pivot[] {
  // Fewer swings than the longest count needs: halve the threshold until there are enough.
  let threshold = THRESHOLD[tf]
  for (;;) {
    const pivots = zigzag(bars, threshold)
    if (pivots.length >= MIN_PIVOTS || threshold < 0.002) return pivots
    threshold *= 0.75
  }
}

const MIN_PIVOTS = 9

function zigzag(bars: readonly Bar[], threshold: number): Pivot[] {
  const pivots: Pivot[] = []
  const first = bars.find((b) => !b.spike)
  if (!first) return pivots
  let dir: 'up' | 'down' | null = null
  let hi: Pivot = { time: first.time, price: first.high }
  let lo: Pivot = { time: first.time, price: first.low }
  for (const b of bars) {
    if (b.spike) continue
    if (dir === null) {
      if (b.high > hi.price) hi = { time: b.time, price: b.high }
      if (b.low < lo.price) lo = { time: b.time, price: b.low }
      if (hi.price >= lo.price * (1 + threshold) && hi.time > lo.time) {
        pivots.push(lo)
        dir = 'up'
      } else if (hi.price >= lo.price * (1 + threshold) && lo.time > hi.time) {
        pivots.push(hi)
        dir = 'down'
      }
      continue
    }
    if (dir === 'up') {
      if (b.high > hi.price) hi = { time: b.time, price: b.high }
      else if (b.low <= hi.price * (1 - threshold)) {
        pivots.push(hi)
        lo = { time: b.time, price: b.low }
        dir = 'down'
      }
    } else {
      if (b.low < lo.price) lo = { time: b.time, price: b.low }
      else if (b.high >= lo.price * (1 + threshold)) {
        pivots.push(lo)
        hi = { time: b.time, price: b.high }
        dir = 'up'
      }
    }
  }
  pivots.push(dir === 'up' ? hi : lo)
  return pivots
}

interface Recipe {
  pattern: Pattern
  points: number
  /** How many pivots before the latest the count ends. */
  endOffset: number
  labels: string[]
  position: string
  invalidationAt: number
  rule: string
  bases: [string, string]
  /** The leg a target is measured from: indexes of its two points. */
  leg: [number, number]
  breakdown: Record<string, number>
}

const IMPULSE_BREAKDOWN = {
  w2_retrace: 0.92,
  w3_extension: 0.84,
  w4_retrace: 0.7,
  alternation: 0.6,
  channel: 0.72,
  momentum: 0.66,
  volume: 0.5,
  subdivision: 0.78,
  penalty_unresolved_subwaves: -0.04,
}
const ZIGZAG_BREAKDOWN = {
  zigzag_b_retrace: 0.88,
  zigzag_c_vs_a: 0.74,
  momentum: 0.6,
  subdivision: 0.7,
  penalty_unresolved_subwaves: -0.03,
}
const FLAT_BREAKDOWN = {
  flat_b_retrace: 0.8,
  flat_c_vs_a: 0.7,
  volume: 0.55,
  subdivision: 0.62,
  penalty_running_flat: -0.06,
}

const RECIPES: Recipe[] = [
  {
    pattern: 'impulse',
    points: 4,
    endOffset: 0,
    labels: ['1', '2', '3'],
    position: 'wave 3 in progress, subwave 3 of 5',
    invalidationAt: 2,
    rule: 'wave 3 below the end of wave 2',
    bases: ['3 = 1.618 × 1', '3 = 2.618 × 1'],
    leg: [0, 1],
    breakdown: IMPULSE_BREAKDOWN,
  },
  {
    pattern: 'zigzag',
    points: 4,
    endOffset: 1,
    labels: ['A', 'B', 'C'],
    position: 'wave C in progress',
    invalidationAt: 2,
    rule: 'wave C beyond the end of wave B',
    bases: ['C = 1 × A', 'C = 1.618 × A'],
    leg: [0, 1],
    breakdown: ZIGZAG_BREAKDOWN,
  },
  {
    pattern: 'impulse',
    points: 6,
    endOffset: 0,
    labels: ['1', '2', '3', '4', '5'],
    position: 'wave 5 in progress',
    invalidationAt: 4,
    rule: 'wave 5 below the end of wave 4',
    bases: ['5 = 0.618 × 1', '5 = 0.382 × (0→3)'],
    leg: [0, 1],
    breakdown: IMPULSE_BREAKDOWN,
  },
  {
    pattern: 'flat',
    points: 4,
    endOffset: 2,
    labels: ['A', 'B', 'C'],
    position: 'wave C in progress',
    invalidationAt: 2,
    rule: 'wave C beyond the end of wave B',
    bases: ['C = 1 × A', 'C = 1.618 × A'],
    leg: [0, 1],
    breakdown: FLAT_BREAKDOWN,
  },
  {
    pattern: 'impulse',
    points: 3,
    endOffset: 0,
    labels: ['1', '2'],
    position: 'wave 2 in progress',
    invalidationAt: 0,
    rule: 'wave 2 below the start of wave 1',
    bases: ['2 = 0.5–0.786 × 1', '2 = 0.5–0.786 × 1'],
    leg: [0, 1],
    breakdown: IMPULSE_BREAKDOWN,
  },
  {
    pattern: 'impulse',
    points: 4,
    endOffset: 2,
    labels: ['1', '2', '3'],
    position: 'wave 3 in progress',
    invalidationAt: 2,
    rule: 'wave 3 below the end of wave 2',
    bases: ['3 = 1.618 × 1', '3 = 2.618 × 1'],
    leg: [0, 1],
    breakdown: IMPULSE_BREAKDOWN,
  },
  {
    pattern: 'zigzag',
    points: 4,
    endOffset: 3,
    labels: ['A', 'B', 'C'],
    position: 'wave C in progress',
    invalidationAt: 2,
    rule: 'wave C beyond the end of wave B',
    bases: ['C = 1 × A', 'C = 1.618 × A'],
    leg: [0, 1],
    breakdown: ZIGZAG_BREAKDOWN,
  },
  {
    pattern: 'impulse',
    points: 6,
    endOffset: 1,
    labels: ['1', '2', '3', '4', '5'],
    position: 'wave 5 in progress',
    invalidationAt: 4,
    rule: 'wave 5 below the end of wave 4',
    bases: ['5 = 0.618 × 1', '5 = 0.382 × (0→3)'],
    leg: [0, 1],
    breakdown: IMPULSE_BREAKDOWN,
  },
]

const SCORES = [0.74, 0.7, 0.66, 0.61, 0.58, 0.52, 0.49, 0.45]

function coefficient(basis: string): number {
  const m = /=\s*([\d.]+)(?:–([\d.]+))?\s*×/.exec(basis)
  return m ? (Number(m[1]) + Number(m[2] ?? m[1])) / 2 : 1
}

function softmax(scores: readonly number[]): number[] {
  const e = scores.map((s) => Math.exp(s / 0.1))
  const sum = e.reduce((a, b) => a + b, 0)
  return e.map((v) => v / sum)
}

const iso = (time: number) => new Date(time * 1000).toISOString().replace('.000Z', 'Z')
const round2 = (n: number) => Math.round(n * 100) / 100

interface FixtureOptions {
  bars: readonly Bar[]
  tf: Timeframe
  instrument?: string
}

/** Eight deterministic counts, ranks 1–8, built from the bars' own swings. */
export function fixtureScenarios({
  bars,
  tf,
  instrument = 'BTCUSDT@binance-spot',
}: FixtureOptions): Scenario[] {
  const pivots = fixturePivots(bars, tf)
  const asOf = iso((bars.at(-1)?.time ?? 0) as number)
  const confidence = softmax(SCORES)
  const out: Scenario[] = []
  RECIPES.forEach((recipe, index) => {
    const end = pivots.length - recipe.endOffset
    const start = end - recipe.points
    if (start < 0) return
    const pts = pivots.slice(start, end)
    const last = pts.length - 1
    const first = pts[0]!
    const tip = pts[last]!
    // The first leg sets the direction: a count's later waves reverse against it.
    const direction = pts[1]!.price >= first.price ? 'up' : 'down'
    const waves: Wave[] = recipe.labels.map((label, i) => ({
      label,
      start: { ts: iso(pts[i]!.time), price: round2(pts[i]!.price), provisional: false },
      end: {
        ts: iso(pts[i + 1]!.time),
        price: round2(pts[i + 1]!.price),
        provisional: i + 1 === last,
      },
      confirmed: i + 1 < last,
    }))
    const inProgress = pts[last - 1]!
    const dir = tip.price >= inProgress.price ? 1 : -1
    const leg = Math.abs(pts[recipe.leg[1]]!.price - pts[recipe.leg[0]]!.price)
    const targets: TargetZone[] = recipe.bases.map((basis, i) => {
      const level = inProgress.price + dir * leg * coefficient(basis) * (i === 0 ? 1 : 1.5)
      const half = leg * 0.03
      return {
        zone: [round2(level - half), round2(level + half)],
        basis: [basis],
        strength: i === 0 ? 0.8 : 0.6,
        confluence: [],
      }
    })
    const rank = index + 1
    const pattern = recipe.pattern
    out.push({
      scenario_id: `scn-${tf}-${rank}`,
      instrument,
      timeframe: tf,
      degree: DEGREE[tf],
      pattern,
      direction,
      position: recipe.position,
      waves,
      invalidation: {
        price: round2(pts[recipe.invalidationAt]!.price),
        // #50 words the rule from the up case; a downward count reads it mirrored.
        rule: direction === 'down' ? recipe.rule.replace(' below ', ' above ') : recipe.rule,
        trigger: rank % 2 === 0 ? 'close_beyond' : 'trade_through',
      },
      targets,
      score: SCORES[index]!,
      relative_confidence: confidence[index]!,
      score_breakdown: { ...recipe.breakdown },
      parent_id: null,
      children: [],
      as_of: asOf,
      status: rank <= 5 ? 'active' : 'candidate',
      rank,
    })
  })
  return out
}

/** Six drifting snapshots of one count (it climbs to its rank), its events and the latest snapshot. */
export function fixtureDetail(s: Scenario, { snapshots = 6 }: { snapshots?: number } = {}) {
  // The count climbed to its rank: three places better at first, then steadily to where it is.
  const climb = [3, 2, 2, 1, 0, 0]
  const asOf = Date.parse(s.as_of) / 1000
  const history: Scenario[] = []
  // Rank 3 has reached its first target: #50's target_hit status overrides active and candidate.
  const hit = s.rank === 3 && s.targets[0] !== undefined
  for (let i = 0; i < snapshots; i++) {
    const back = snapshots - 1 - i
    const last = i === snapshots - 1
    const rank = last ? (s.rank ?? null) : Math.max(1, (s.rank ?? 1) + (climb[i] ?? 3))
    const drift = back * 0.015
    history.push({
      ...s,
      as_of: iso(asOf - back * TF_SECONDS[s.timeframe]),
      rank,
      status: last && hit ? 'target_hit' : rank !== null && rank <= 5 ? 'active' : 'candidate',
      relative_confidence: last
        ? s.relative_confidence
        : Math.max(0.01, s.relative_confidence - drift),
      invalidation:
        back >= 3
          ? { ...s.invalidation, price: round2(s.invalidation.price * 0.99) }
          : s.invalidation,
      targets:
        back >= 4
          ? s.targets.map((t) => ({
              ...t,
              zone: [round2(t.zone[0] * 0.97), round2(t.zone[1] * 0.97)] as [number, number],
            }))
          : s.targets,
    })
  }
  const events: ScenarioEvent[] = [
    { ts: history[0]!.as_of, type: 'created', payload: { rank: history[0]!.rank } },
    { ts: history[Math.min(3, snapshots - 1)]!.as_of, type: 'rescored', payload: { rank: 2 } },
  ]
  if (hit && s.targets[0]) {
    events.push({
      ts: history[snapshots - 1]!.as_of,
      type: 'target_hit',
      payload: {
        zone: 0,
        low: s.targets[0].zone[0],
        high: s.targets[0].zone[1],
        basis: s.targets[0].basis,
      },
    })
  }
  return {
    scenario: hit ? { ...s, status: 'target_hit' } : s,
    history,
    history_has_more: false,
    events,
  } satisfies ScenarioDetail
}

/** A count that has ended: its last snapshot carries the status and no rank. */
export function fixtureTerminal(
  s: Scenario,
  status: Extract<ScenarioStatus, 'invalidated' | 'superseded' | 'completed' | 'target_hit'>,
): ScenarioDetail {
  const base = fixtureDetail(s)
  // Only invalidated and superseded are ended (no rank, not current); a completed count stays
  // ranked and current while the search still finds it (#50).
  const ended = status === 'invalidated' || status === 'superseded'
  const final: Scenario = ended
    ? { ...s, status, rank: null, current: false, relative_confidence: 0 }
    : { ...s, status, current: true }
  const history = [...base.history.slice(0, -1), final]
  const ts = final.as_of
  const events: ScenarioEvent[] = base.events.filter((e) => e.type === 'created')
  if (status === 'invalidated') {
    events.push({
      ts,
      type: 'invalidated',
      payload: {
        rule: s.invalidation.rule,
        price: s.invalidation.price,
        trigger: s.invalidation.trigger,
        reason: 'invalidated',
      },
    })
  } else if (status === 'superseded') {
    events.push({
      ts,
      type: 'superseded',
      payload: { reason: 'wave_extended', rule: s.invalidation.rule },
    })
  } else if (status === 'completed') {
    events.push({ ts, type: 'completed', payload: {} })
  } else if (s.targets[0]) {
    events.push({
      ts,
      type: 'target_hit',
      payload: {
        zone: 0,
        low: s.targets[0].zone[0],
        high: s.targets[0].zone[1],
        basis: s.targets[0].basis,
      },
    })
  }
  return { scenario: final, history, history_has_more: false, events }
}

/**
 * A finished impulse whose correction is running (#104): completed, every wave closed, and zones
 * measured back from its end.
 */
export function fixtureCorrection(s: Scenario): ScenarioDetail {
  const start = s.waves[0]!.start.price!
  const end = s.waves.at(-1)!.end.price!
  // The correction runs against the finished wave; its far side is the wave's own end.
  const sign = s.direction === 'up' ? 1 : -1
  const length = Math.abs(end - start)
  const zone = (ratio: number): [number, number] => {
    const level = end - sign * ratio * length
    const half = length * 0.02
    return [round2(level - half), round2(level + half)]
  }
  const position = 'impulse complete, correction in progress'
  return fixtureTerminal(
    {
      ...s,
      position,
      position_notation: position,
      waves: s.waves.map((w) => ({
        ...w,
        end: { ...w.end, provisional: false },
        confirmed: true,
      })),
      invalidation: {
        ...s.invalidation,
        price: end,
        rule: `wave ${s.waves.at(-1)!.label} extends beyond its end`,
      },
      targets: [
        {
          zone: zone(0.382),
          basis: ['Correction = 0.382 × (0→5)', 'Correction at the end of 4'],
          strength: 2,
          confluence: [],
        },
        { zone: zone(0.618), basis: ['C = 1 × A'], strength: 1, confluence: [] },
      ],
    },
    'completed',
  )
}

/** Puts a current list (and optionally details) in the query cache, as the screens read them. */
export function seedScenarioQueries(
  client: QueryClient,
  opts: {
    instrument: string
    tf: Timeframe
    scenarios: Scenario[]
    details?: ScenarioDetail[]
  },
) {
  const list: ScenarioList = { instrument: opts.instrument, scenarios: opts.scenarios }
  client.setQueryData(scenarioKeys.current(opts.instrument, opts.tf), list)
  for (const d of opts.details ?? [])
    client.setQueryData(scenarioKeys.detail(d.scenario.scenario_id), d)
}

/** A seed that adds the `scn-1` detail (see `fixtureSelected`) to the cache, then runs `more`. */
export function withSelectedScenario(more?: (client: QueryClient) => void) {
  return (client: QueryClient) => {
    client.setQueryData(scenarioKeys.detail('scn-1'), fixtureSelected())
    more?.(client)
  }
}

/** The count that tests and stories select as `scn-1` (opt in with `withSelectedScenario`). */
export function fixtureSelected(): ScenarioDetail {
  const first = fixtureScenarios({ bars: fixtureBars({ count: 300, tf: '1d' }), tf: '1d' })[0]!
  return fixtureDetail({ ...first, scenario_id: 'scn-1' })
}

/** The chart's recent-candles query, so a screen can show distances from the last close. */
export function seedLastClose(
  client: QueryClient,
  { instrument, tf, bars }: { instrument: string; tf: Timeframe; bars: readonly Bar[] },
) {
  client.setQueryData([...queryKeys.candles, instrument, tf, 'recent'], {
    bars: bars.slice(-200),
    hasMore: false,
    oldestTs: null,
  })
}

/** `s` with time windows on: the same window on each of its targets, or none on them. */
export function fixtureTimeWindow(s: Scenario, window: TimeWindow | null): Scenario {
  return { ...s, time_windows: true, targets: s.targets.map((t) => ({ ...t, window })) }
}
