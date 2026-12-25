/** The owner's first road map (#105) in the states it passes through. No tests here. */
import type { QueryClient } from '@tanstack/react-query'

import type { Bar } from '@/features/chart/candles'
import { agreementKey, zoneKey } from '@/features/roadmap/engineApi'
import { queryKeys } from '@/lib/queryKeys'
import type { Timeframe } from '@/lib/contract'
import type {
  Agreement,
  EngineCount,
  RoadMap,
  RoadMapList,
  RoadMapStage,
  TimeframeView,
  Zone,
  ZoneMeasure,
} from '@/lib/roadMaps'
import { fixtureBars } from '@/test/candles'

export const LAST_CLOSE = 49_415

function stage(number: number, over: Partial<RoadMapStage>): RoadMapStage {
  return {
    number,
    direction: number % 2 ? 'down' : 'up',
    low: null,
    high: null,
    window_from: null,
    window_to: null,
    note: null,
    cancel_below: null,
    cancel_above: null,
    entered_at: null,
    extreme: null,
    extreme_at: null,
    done_at: null,
    done_by: null,
    ...over,
  }
}

const stages: RoadMapStage[] = [
  stage(1, {
    low: 31_000,
    high: 33_000,
    window_from: '2027-01-01',
    window_to: '2027-03-31',
    cancel_above: 64_603.12,
    note: 'The last leg of the bear market.',
  }),
  stage(2, {
    low: 90_000,
    high: 100_000,
    window_from: '2028-01-01',
    window_to: '2029-12-31',
    cancel_above: 126_199.63,
  }),
  stage(3, {
    low: 2_700,
    high: 3_300,
    window_from: '2030-10-01',
    window_to: '2031-03-31',
  }),
  stage(4, { low: 126_199.63 }),
]

const waiting: RoadMap = {
  id: 1,
  name: 'Crash and recovery',
  instrument: 'BTCUSDT@binance-spot',
  reversal: 0.1,
  revision: 1,
  status: 'active',
  status_at: '2026-12-01T09:00:00Z',
  stages,
  active: {
    number: 1,
    entered: false,
    entry_price: 33_000,
    done_level: null,
    cancel_below: null,
    cancel_above: { price: 64_603.12, own: true },
  },
  cancelled: null,
  price: { price: LAST_CLOSE, at: '2026-12-21T14:59:00Z' },
  evaluated_through: '2026-12-21T14:59:00Z',
  created_at: '2026-12-01T09:00:00Z',
  updated_at: '2026-12-01T09:00:00Z',
}

/** The first stage with some progress. */
function withStages(changes: Partial<RoadMapStage>[]): RoadMapStage[] {
  return stages.map((s, i) => ({ ...s, ...changes[i] }))
}

export const roadMaps = {
  waiting,
  /** Price is in stage 1's zone. */
  reached: {
    ...waiting,
    stages: withStages([
      { entered_at: '2026-11-18T10:00:00Z', extreme: 31_800, extreme_at: '2026-12-02T10:00:00Z' },
    ]),
    active: { ...waiting.active!, entered: true, done_level: 34_980 },
    price: { price: 32_400, at: '2026-12-21T14:59:00Z' },
  } satisfies RoadMap,
  /** Stage 1 done early, stage 2 running. */
  second: {
    ...waiting,
    stages: withStages([
      {
        entered_at: '2026-07-10T10:00:00Z',
        extreme: 31_500,
        extreme_at: '2026-08-05T10:00:00Z',
        done_at: '2026-09-14T10:00:00Z',
        done_by: 'price',
      },
    ]),
    active: {
      number: 2,
      entered: false,
      entry_price: 90_000,
      done_level: null,
      cancel_below: { price: 31_500, own: false },
      cancel_above: { price: 126_199.63, own: true },
    },
  } satisfies RoadMap,
  cancelled: {
    ...waiting,
    status: 'cancelled',
    status_at: '2026-12-10T10:00:00Z',
    active: null,
    cancelled: { price: 64_603.12, side: 'above', own: true },
  } satisfies RoadMap,
  done: {
    ...waiting,
    status: 'done',
    status_at: '2026-12-10T10:00:00Z',
    active: null,
    stages: stages.map((s) => ({
      ...s,
      done_at: '2026-12-10T10:00:00Z',
      done_by: 'manual' as const,
    })),
  } satisfies RoadMap,
}

export function roadMapList(maps: RoadMap[] = [waiting]): RoadMapList {
  return { road_maps: maps, defaults: { reversal: 0.1, max_stages: 12, max_road_maps: 20 } }
}

export function seedRoadMaps(client: QueryClient, maps: RoadMap[] = [waiting]) {
  client.setQueryData([...queryKeys.roadMaps, 'list'], roadMapList(maps))
  for (const map of maps) {
    if (map.active) {
      const first = map.active.number === 1
      seedAgreement(client, map, first ? agreements.agreeing : agreements.secondStage)
    }
  }
}

export function seedAgreement(client: QueryClient, map: RoadMap, found: Agreement) {
  client.setQueryData(agreementKey(map, map.active!), found)
}

export function seedZone(client: QueryClient, zone: Zone, found: ZoneMeasure) {
  client.setQueryData(zoneKey(zone), found)
}

function count(rank: number, over: Partial<EngineCount>): EngineCount {
  return {
    scenario_id: `BTCUSDT@binance-spot:1d:${rank}`,
    rank,
    pattern: 'zigzag',
    direction: 'down',
    position: 'wave C in progress',
    next_move: 'down',
    relative_confidence: 0.3,
    calibrated: null,
    verdict: 'agrees',
    target: { low: 31_200, high: 32_400, basis: ['C = 1 × A'], log_scale: true },
    ...over,
  }
}

function view(timeframe: Timeframe, over: Partial<TimeframeView> = {}): TimeframeView {
  return {
    timeframe,
    as_of: '2026-12-21T14:00:00Z',
    stale: false,
    counts: 5,
    agreeing: [],
    agreeing_likelihood: 0,
    same_direction_likelihood: 0,
    leading: null,
    ...over,
  }
}

const leader = count(1, {
  pattern: 'impulse',
  direction: 'up',
  position: 'wave (3) in progress',
  next_move: 'up',
  relative_confidence: 0.41,
  verdict: 'disagrees',
  target: { low: 126_000, high: 131_000, basis: ['(3) = 1.618 × (1)'], log_scale: true },
})

const SECOND_TARGET = {
  low: 92_000,
  high: 96_000,
  basis: ['(3) = 1.618 × (1)'],
  log_scale: true,
}

function agreementOf(timeframes: TimeframeView[], over: Partial<Agreement> = {}): Agreement {
  return {
    road_map_id: 1,
    status: 'active',
    stage: { number: 1, direction: 'down', low: 31_000, high: 33_000 },
    instrument: 'BTCUSDT@binance-spot',
    counts_instrument: 'BTCUSDT@binance-spot',
    price: { price: LAST_CLOSE, at: '2026-12-21T14:59:00Z' },
    timeframes,
    ...over,
  }
}

export const agreements = {
  agreeing: agreementOf([
    view('1w', {
      agreeing: [
        count(1, {
          relative_confidence: 0.46,
          calibrated: {
            probability: 0.43,
            sample_size: 214,
            low: 0.36,
            high: 0.5,
            basis: 'counts',
            pooled: false,
            timeframes: ['1w'],
            method: 'replayed',
          },
        }),
      ],
      agreeing_likelihood: 0.46,
      same_direction_likelihood: 0.46,
    }),
    view('1d', {
      agreeing: [count(2, { relative_confidence: 0.27 })],
      agreeing_likelihood: 0.27,
      same_direction_likelihood: 0.33,
      leading: leader,
    }),
  ]),
  disagreeing: agreementOf([
    view('1w', {
      stale: true,
      as_of: '2026-12-07T00:00:00Z',
      leading: count(1, {
        verdict: 'short',
        target: { low: 40_000, high: 42_000, basis: ['C = 0.618 × A'], log_scale: false },
      }),
    }),
    view('1d', { leading: leader }),
  ]),
  noCounts: agreementOf([
    view('1w', { counts: 0, as_of: null }),
    view('1d', { counts: 0, as_of: null }),
  ]),
  secondStage: agreementOf(
    [
      view('1w', {
        agreeing: [{ ...leader, verdict: 'agrees', target: SECOND_TARGET }],
        agreeing_likelihood: 0.41,
        same_direction_likelihood: 0.41,
      }),
      view('1d', { leading: count(1, { verdict: 'disagrees' }) }),
    ],
    { stage: { number: 2, direction: 'up', low: 90_000, high: 100_000 } },
  ),
  notAnalysed: agreementOf([], { instrument: 'ETHUSDT@binance-spot', counts_instrument: null }),
}

export const stageZone: Zone = { instrument: 'BTCUSDT@binance-spot', low: 31_000, high: 33_000 }

function measured(over: Partial<ZoneMeasure>): ZoneMeasure {
  return {
    instrument: stageZone.instrument,
    series: stageZone.instrument,
    low: stageZone.low,
    high: stageZone.high,
    inside: [],
    left_out: 0,
    below: null,
    above: null,
    notes: [],
    stale: [],
    ...over,
  }
}

export const measures = {
  levels: measured({
    inside: [
      {
        low: 32_101.4,
        high: 32_101.4,
        source: 'retracement',
        text: '0.786 of the rise from the low of Nov 2022 to the high of Oct 2025 on a log scale (1w and 1d swings)',
      },
      { low: 31_200, high: 32_400, source: 'target', text: 'C = 1 × A (1w count 1, zigzag down)' },
      {
        low: 32_800,
        high: 32_800,
        source: 'gap',
        text: 'open CME gap of 12 Dec 2022, at 33,100 on CME, as a spot price (approximate)',
      },
    ],
  }),
  nothing: measured({
    below: {
      low: 29_000,
      high: 29_000,
      source: 'retracement',
      text: '0.786 of the rise from the low of Nov 2022 to the high of Oct 2025 (1w swings)',
      distance_pct: -0.065,
    },
    above: {
      low: 38_400,
      high: 39_100,
      source: 'target',
      text: 'C = 0.618 × A (1d count 2, zigzag down)',
      distance_pct: 0.164,
    },
    notes: ['No wave targets: this instrument is not analysed'],
  }),
}

/** The fixture bars, scaled so that the newest closes at `LAST_CLOSE`. */
export function roadMapBars(tf: Timeframe, count = 400): Bar[] {
  const bars = fixtureBars({ count, tf, volatility: tf === '1w' ? 0.05 : 0.015 })
  const scale = LAST_CLOSE / bars.at(-1)!.close
  const round = (n: number) => Math.round(n * scale * 100) / 100
  return bars.map((b) => ({
    ...b,
    open: round(b.open),
    high: round(b.high),
    low: round(b.low),
    close: round(b.close),
  }))
}
