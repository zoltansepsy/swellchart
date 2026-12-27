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

describe('WavePrimitive geometry and pills', () => {
  it('places a pill above a wave end that rose and below one that fell', () => {
    const prim = make(drawing)
    const last = hl.points.length - 1
    const p = hl.points[last]!
    const x = toX(p.time)
    const y = toY(p.price)
    // The newest pill is always kept, centred on its wave end.
    const hit = prim.hitTest(x, p.side === 'above' ? y - 15 : y + 15)
    expect(hit).toMatchObject({ externalId: p.id, hitTestPriority: 2, zOrder: 'top' })
  })

  it('leaves out a pill that overlaps a newer one, and keeps the newest', () => {
    // Every time at one x: all pills would overlap, so only the newest stays.
    const prim = make(drawing, true)
    const last = hl.points[hl.points.length - 1]!
    const hit = prim.hitTest(0, last.side === 'above' ? 185 : 215)
    expect(hit?.externalId).toBe(last.id)
    // The first wave's pill is not there: the newest stands on the same spot.
    const first = hl.points[0]!
    if (first.side === last.side) expect(hit?.externalId).not.toBe(first.id)
  })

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
    expect(hit?.externalId).toMatch(/^scn\|.*\|(line|w\d+)$/)
  })
})

describe('wave ends without a pill', () => {
  it('answer with their label under the pointer and a finger', () => {
    const prim = make(drawing)
    const pills = new Set<string>()
    for (const p of hl.points) {
      const hit = prim.hitTest(toX(p.time), toY(p.price) + (p.side === 'above' ? -15 : 15))
      if (hit?.externalId === p.id) pills.add(p.id)
    }
    // Zoomed out so far that all stand on one spot: one label shows, the end still answers.
    const tight = make(drawing, true)
    expect(tight.hitTest(0, 200)?.externalId).toMatch(/\|w\d+$/)
    expect(tight.hitTest(0, 202, 16)?.externalId).toMatch(/\|w\d+$/)
    expect(pills.size).toBeGreaterThan(0)
  })
})

describe('WavePrimitive hitTest order', () => {
  const prim = make(drawing)
  const inv = drawing.invalidation!

  it('hits the invalidation line right of the count, and only on it', () => {
    const y = toY(inv.price)
    expect(prim.hitTest(PANE_WIDTH - 20, y + 2)).toMatchObject({
      externalId: inv.id,
      hitTestPriority: 1,
      zOrder: 'normal',
    })
    expect(prim.hitTest(PANE_WIDTH - 20, y + 30)).toBeNull()
  })

  it('does not hit the invalidation line left of where it starts', () => {
    const y = toY(inv.price)
    const from = toX(inv.from)
    expect(prim.hitTest(from - 50, y)?.externalId ?? null).not.toBe(inv.id)
  })

  it('hits a segment of the highlighted count as its line, with lower priority than a pill', () => {
    const a = hl.points[0]!
    const b = hl.points[1]!
    const mx = (toX(a.time) + toX(b.time)) / 2
    const my = (toY(a.price) + toY(b.price)) / 2
    const hit = prim.hitTest(mx, my)
    expect(hit).toMatchObject({ hitTestPriority: 1 })
    expect(hit?.externalId).toBe(`scn|${hl.id}|line`)
  })

  it('prefers the pill over the line passing under it', () => {
    const p = hl.points[0]!
    const x = toX(p.time)
    const y = toY(p.price)
    const hit = prim.hitTest(x, p.side === 'above' ? y - 15 : y + 15)
    expect(hit?.externalId).toBe(p.id)
    expect(hit?.hitTestPriority).toBe(2)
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
  // One wave end at (100, 500) with its pill below, and another count's line under that pill.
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
    invalidation: { id: 'scn|a|inv', from: day(200), price: 90_000, label: 'x' },
    zones: [],
    tags: [],
  }
  // The pill: 1 × 7.5 px of text and 12 of padding, 6 px below the end, 18 high.
  const PILL = { left: 90.25, right: 109.75, top: 506, bottom: 524 }

  it('takes the pill under it, not the line of another count within reach', () => {
    const prim = make(two)
    expect(prim.hitTest(100, 516, 16)).toMatchObject({ externalId: 'scn|a|w0', distance: 0 })
  })

  it('reaches a pill 16 px off and no further', () => {
    const prim = make({ ...two, counts: [two.counts[1]!] })
    expect(prim.hitTest(100, PILL.bottom + 16, 16)?.externalId).toBe('scn|a|w0')
    expect(prim.hitTest(100, PILL.bottom + 17, 16)).toBeNull()
  })

  it('reaches a wave line and the invalidation line 16 px off and no further', () => {
    const prim = make(two)
    // Count b's line at y 516, clear of the pill from x 126 on.
    for (const [off, id] of [
      [0, 'scn|b|line'],
      [16, 'scn|b|line'],
      [17, undefined],
    ] as const) {
      expect(prim.hitTest(140, 516 + off, 16)?.externalId).toBe(id)
    }
    for (const [off, id] of [
      [0, 'scn|a|inv'],
      [-16, 'scn|a|inv'],
      [-17, undefined],
    ] as const) {
      expect(prim.hitTest(300, 900 + off, 16)?.externalId).toBe(id)
    }
  })
})
