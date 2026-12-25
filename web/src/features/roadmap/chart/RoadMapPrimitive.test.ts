import type { Logical, SeriesAttachedParameter, SeriesType, Time } from 'lightweight-charts'
import { describe, expect, it } from 'vitest'

import {
  boxId,
  parseRoadHit,
  pillId,
  roadDrawing,
  roadSummary,
} from '@/features/roadmap/chart/drawing'
import { RoadMapPrimitive } from '@/features/roadmap/chart/RoadMapPrimitive'
import { seconds } from '@/features/roadmap/chart/layout'
import type { RoadMap } from '@/lib/roadMaps'
import { LAST_CLOSE, roadMaps } from '@/test/roadMapFixtures'

const last = { time: seconds('2026-12-21T00:00:00Z'), price: LAST_CLOSE }
const DAY = 86_400
const WIDTH = 1000
const HEIGHT = 500

/** A pane showing `days` from the last bar onwards and prices from `min` to `max`. */
function attach(
  map: RoadMap,
  {
    days = 2000,
    start = 0,
    min = 0,
    max = 200_000,
    whole = false,
  }: { days?: number; start?: number; min?: number; max?: number; whole?: boolean } = {},
) {
  const primitive = new RoadMapPrimitive({
    timeToLogical: (t) => ((t - last.time) / DAY) as Logical,
    logicalToX: (i) => ((i - start) / days) * WIDTH,
  })
  primitive.attached({
    chart: {
      timeScale: () => ({ width: () => WIDTH }),
      paneSize: () => ({ width: WIDTH, height: HEIGHT }),
    },
    series: { priceToCoordinate: (p: number) => HEIGHT * (1 - (p - min) / (max - min)) },
    requestUpdate: () => {},
  } as unknown as SeriesAttachedParameter<Time, SeriesType>)
  primitive.setDrawing(roadDrawing(map, last, whole))
  primitive.updateAllViews()
  return primitive
}

const x = (date: string, days = 2000) => ((seconds(date) - last.time) / DAY / days) * WIDTH
const y = (price: number, min = 0, max = 200_000) => HEIGHT * (1 - (price - min) / (max - min))

describe('RoadMapPrimitive', () => {
  it('hits a box by its stage, with the mouse and with a finger', () => {
    const primitive = attach(roadMaps.waiting)
    const inside = [x('2027-02-01T00:00:00Z'), y(32_000)] as const
    expect(primitive.hitTest(...inside)?.externalId).toBe(boxId(1, 1))
    const below = [inside[0], y(31_000) + 8] as const
    expect(primitive.hitTest(...below)).toBeNull()
    expect(primitive.hitTest(...below, 22)?.externalId).toBe(boxId(1, 1))
  })

  it('draws a thin zone at least 4 px high', () => {
    // 2,700–3,300 is 1.5 px on this scale.
    const primitive = attach(roadMaps.waiting)
    const centre = y(3_000)
    const inside = x('2031-01-01T00:00:00Z')
    expect(primitive.hitTest(inside, centre - 1.9)?.externalId).toBe(boxId(1, 3))
    expect(primitive.hitTest(inside, centre + 1.9)?.externalId).toBe(boxId(1, 3))
    expect(primitive.hitTest(inside, centre - 3)).toBeNull()
  })

  it('takes an open-ended box only near its edge', () => {
    const primitive = attach(roadMaps.waiting)
    const inside = x('2031-05-01T00:00:00Z')
    expect(primitive.hitTest(inside, y(126_199.63) - 40)?.externalId).toBe(boxId(1, 4))
    expect(primitive.hitTest(inside, y(126_199.63) - 80)).toBeNull()
  })

  it.each([
    ['below', { min: 40_000, max: 60_000 }, [WIDTH - 20, HEIGHT - 18]],
    ['above', { min: 0, max: 20_000 }, [WIDTH - 20, 18]],
    ['to the right of', { days: 5 }, [WIDTH - 20, y(33_000) + 10]],
  ] as const)('points to the active zone %s the view', (_, view, [px, py]) => {
    const primitive = attach(roadMaps.waiting, view)
    expect(primitive.hitTest(px, py)?.externalId).toBe(pillId(1))
  })

  it('points to nothing on a cancelled map', () => {
    const primitive = attach(roadMaps.cancelled, { min: 40_000, max: 60_000 })
    expect(primitive.hitTest(WIDTH - 20, HEIGHT - 18)).toBeNull()
  })

  it('asks for its own price range only while the whole map is shown', () => {
    expect(attach(roadMaps.waiting).autoscaleInfo()).toBeNull()
    expect(attach(roadMaps.waiting, { whole: true }).autoscaleInfo()?.priceRange).toEqual({
      minValue: 2_700,
      maxValue: 126_199.63 * 1.25,
    })
  })

  it('hits nothing once cleared', () => {
    const primitive = attach(roadMaps.waiting)
    primitive.setDrawing(null)
    expect(primitive.hitTest(x('2027-02-01T00:00:00Z'), y(32_000))).toBeNull()
  })

  it('reads its own hit ids only', () => {
    expect(parseRoadHit(boxId(3, 2))).toEqual({ mapId: 3, part: 2 })
    expect(parseRoadHit(pillId(3))).toEqual({ mapId: 3, part: 'fit' })
    expect(parseRoadHit('plan:3:entry')).toBeNull()
  })
})

describe('roadSummary', () => {
  it('words an open-ended stage', () => {
    const last = roadMaps.waiting.stages[3]!
    expect(roadSummary({ ...roadMaps.waiting, stages: [{ ...last, number: 1 }] })).toContain(
      'up, above 126,199.63.',
    )
  })
})
