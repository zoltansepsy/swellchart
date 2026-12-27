import type { Logical, SeriesAttachedParameter, SeriesType, Time } from 'lightweight-charts'
import { describe, expect, it, vi } from 'vitest'

import {
  buildDrawing,
  type PointDraw,
  type ScenarioDrawing,
} from '@/features/scenarios/chart/drawing'
import { WavePrimitive, distanceToSegment } from '@/features/scenarios/chart/WavePrimitive'
import { fixtureBars } from '@/test/candles'
import { fixtureScenarios } from '@/test/scenarioFixtures'

const bars = fixtureBars({ count: 300, tf: '1d' })
const scenarios = fixtureScenarios({ bars, tf: '1d' })
const top5 = scenarios.slice(0, 5)
const DAY = 86_400
const T0 = bars[0]!.time as number
const PANE_WIDTH = 3000
const PX_PER_BAR = 10

/** x = bar index × 10, y = price / 100: finite everywhere, easy to read. */
const toX = (t: number) => ((t - T0) / DAY) * PX_PER_BAR
const toY = (p: number) => p / 100

function attach(prim: WavePrimitive, flat = false): { requestUpdate: ReturnType<typeof vi.fn> } {
  const requestUpdate = vi.fn()
  const param = {
    chart: {
      timeScale: () => ({
        width: () => PANE_WIDTH,
        logicalToCoordinate: (l: number) => l * PX_PER_BAR,
      }),
    },
    series: { priceToCoordinate: flat ? () => 200 : toY },
    requestUpdate,
  } as unknown as SeriesAttachedParameter<Time, SeriesType>
  prim.attached(param)
  return { requestUpdate }
}

/** `collapse` puts every wave end at one point, as a fully zoomed-out chart does. */
function make(drawing: ScenarioDrawing, collapse = false) {
  const prim = new WavePrimitive({
    timeToLogical: (t) => (collapse ? 0 : (t - T0) / DAY) as Logical,
  })
  attach(prim, collapse)
  prim.setDrawing(drawing)
  prim.updateAllViews()
  return prim
}

const highlighted = top5[0]!
const drawing = buildDrawing(top5, highlighted)
const hl = drawing.counts.at(-1)!

describe('WavePrimitive geometry', () => {
  it('requests a redraw when a new drawing arrives and when the live end changes', () => {
    const prim = new WavePrimitive({ timeToLogical: (t) => ((t - T0) / DAY) as Logical })
    const { requestUpdate } = attach(prim)
    prim.setDrawing(drawing)
    expect(requestUpdate).toHaveBeenCalledTimes(1)
    prim.setDrawing(drawing) // the same object: nothing to do
    expect(requestUpdate).toHaveBeenCalledTimes(1)
    const end = { time: hl.points.at(-1)!.time, price: 1 }
    prim.setLiveEnds(new Map([[hl.id, end as never]]))
    expect(requestUpdate).toHaveBeenCalledTimes(2)
    prim.setLiveEnds(new Map([[hl.id, { ...end } as never]]))
    expect(requestUpdate).toHaveBeenCalledTimes(2)
  })

  it('moves the live end of the wave in progress to the extreme since it began', () => {
    const prim = new WavePrimitive({ timeToLogical: (t) => ((t - T0) / DAY) as Logical })
    attach(prim)
    prim.setDrawing(drawing)
    const live = hl.live
    expect(live).not.toBeNull()
    const lastTime = hl.points[live!]!.time
    prim.setLiveEnds(new Map([[hl.id, { time: lastTime, price: 5_000_000 } as never]]))
    prim.updateAllViews()
    // A point on the moved segment's end is now a line hit; the stored end is not.
    const hit = prim.hitTest(toX(lastTime), toY(5_000_000))
    expect(hit?.externalId).toMatch(/^scn\|.*\|line$/)
  })
})

describe('WavePrimitive hitTest order', () => {
  const prim = make(drawing)

  it('hits a segment of the highlighted count as its line', () => {
    const a = hl.points[0]!
    const b = hl.points[1]!
    const mx = (toX(a.time) + toX(b.time)) / 2
    const my = (toY(a.price) + toY(b.price)) / 2
    const hit = prim.hitTest(mx, my)
    expect(hit).toMatchObject({ hitTestPriority: 1, zOrder: 'normal' })
    expect(hit?.externalId).toBe(`scn|${hl.id}|line`)
  })

  it('finds a ghost by its line, and the highlighted count first where they cross', () => {
    const ghost = drawing.counts[0]!
    const a = ghost.points[1]!
    const b = ghost.points[2]!
    const hit = prim.hitTest((toX(a.time) + toX(b.time)) / 2, (toY(a.price) + toY(b.price)) / 2)
    expect(hit?.externalId).toMatch(/^scn\|.+\|line$/)
  })

  it('misses empty space', () => {
    expect(prim.hitTest(1, 1)).toBeNull()
  })
})

describe('distanceToSegment', () => {
  it('measures to the nearest point of the segment', () => {
    expect(distanceToSegment(5, 3, 0, 0, 10, 0)).toBe(3)
    expect(distanceToSegment(-4, 3, 0, 0, 10, 0)).toBe(5)
  })
  it('is infinite for a point off the scales', () => {
    expect(distanceToSegment(0, 0, NaN, 0, 1, 1)).toBe(Infinity)
  })
})

describe('WavePrimitive under a finger', () => {
  // Two counts, each a level line.
  const day = (x: number) => (T0 + (x / PX_PER_BAR) * DAY) as PointDraw['time']
  const count = (id: string, highlighted: boolean, from: number, to: number, price: number) => ({
    id,
    rank: highlighted ? 1 : 2,
    tone: 'invalidation' as const,
    highlighted,
    start: { time: day(from), price },
    points: [
      {
        id: `scn|${id}|w0`,
        time: day(to),
        price,
        label: '1',
        plain: '1',
        side: 'below' as const,
        hollow: false,
      },
    ],
    live: null,
  })
  const two: ScenarioDrawing = {
    counts: [count('b', false, 40, 160, 51_600), count('a', true, 40, 100, 50_000)],
    invalidation: null,
    zones: [],
    levels: [],
  }

  it('reaches a wave line 16 px off and no further', () => {
    const prim = make(two)
    for (const [off, id] of [
      [0, 'scn|b|line'],
      [16, 'scn|b|line'],
      [17, undefined],
    ] as const) {
      expect(prim.hitTest(140, 516 + off, 16)?.externalId).toBe(id)
    }
  })
})
