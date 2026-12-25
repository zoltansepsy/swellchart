/** The owner's first road map (#105) in the states it passes through. No tests here. */
import type { QueryClient } from '@tanstack/react-query'

import type { Bar } from '@/features/chart/candles'
import { queryKeys } from '@/lib/queryKeys'
import type { Timeframe } from '@/lib/contract'
import type { RoadMap, RoadMapList, RoadMapStage } from '@/lib/roadMaps'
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
