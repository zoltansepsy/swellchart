import { describe, expect, it } from 'vitest'

import { TF_SECONDS } from '@/features/chart/candles'
import {
  COMPACT,
  currentNumber,
  fillX,
  fitRange,
  fitTimeframe,
  pathPoints,
  placeLabels,
  priceRange,
  seconds,
  stageBoxes,
  type LabelItem,
  type PlacedLabel,
} from '@/features/roadmap/chart/layout'
import type { RoadMap, RoadMapStage } from '@/lib/roadMaps'
import { LAST_CLOSE, roadMaps } from '@/test/roadMapFixtures'

const now = seconds('2026-12-21T00:00:00Z')
const at = (date: string) => seconds(`${date}T00:00:00Z`)

/** The fixture map with no dates on any stage. */
const undated: RoadMap = {
  ...roadMaps.waiting,
  stages: roadMaps.waiting.stages.map((s) => ({ ...s, window_from: null, window_to: null })),
}

describe('stageBoxes', () => {
  it('follows the windows, the day after the latest one included', () => {
    const boxes = stageBoxes(roadMaps.waiting, now)
    expect(boxes.map((b) => [b.from, b.to])).toEqual([
      [at('2027-01-01'), at('2027-04-01')],
      [at('2028-01-01'), at('2030-01-01')],
      [at('2030-10-01'), at('2031-04-01')],
      [at('2031-04-01'), null],
    ])
    expect(boxes.map((b) => b.state)).toEqual(['active', 'ahead', 'ahead', 'ahead'])
  })

  it('without dates starts each box where the last one ends', () => {
    const boxes = stageBoxes(undated, now)
    expect(boxes[0]).toMatchObject({ from: now, to: null })
    expect(boxes.every((b) => b.from === now && b.to === null)).toBe(true)
  })

  it('a stage done before its window starts where price was', () => {
    const [done, next] = stageBoxes(roadMaps.second, now)
    expect(done).toMatchObject({
      state: 'done',
      from: seconds('2026-07-10T10:00:00Z'),
      to: seconds('2026-09-14T10:00:00Z'),
    })
    expect(next!.state).toBe('active')
  })

  it('a cancelled map has no active stage', () => {
    expect(stageBoxes(roadMaps.cancelled, now).map((b) => b.state)).not.toContain('active')
    expect(currentNumber(roadMaps.cancelled)).toBe(1)
    expect(currentNumber(roadMaps.done)).toBeNull()
  })
})

describe('pathPoints', () => {
  const last = { time: now, price: LAST_CLOSE }

  it('goes through the middle of every window of a new map', () => {
    const path = pathPoints(roadMaps.waiting, last)
    expect(path.past).toEqual([])
    expect(path.now).toEqual(last)
    expect(path.ahead.map((a) => a.number)).toEqual([1, 2, 3, 4])
    expect(path.ahead[0]!.time).toBe((at('2027-01-01') + at('2027-04-01')) / 2)
    expect(path.ahead[3]!.time).toBeNull()
  })

  it('starts at the extremes of a half-done map', () => {
    const path = pathPoints(roadMaps.second, last)
    expect(path.past).toEqual([{ time: seconds('2026-08-05T10:00:00Z'), price: 31_500 }])
    expect(path.ahead.map((a) => a.number)).toEqual([2, 3, 4])
  })

  it('leaves a window that is over to the spacing', () => {
    const late = { time: at('2028-02-01'), price: LAST_CLOSE }
    const path = pathPoints(roadMaps.waiting, late)
    expect(path.ahead[0]!.time).toBeNull()
  })

  it('has nothing ahead once cancelled', () => {
    expect(pathPoints(roadMaps.cancelled, last).ahead).toEqual([])
  })
})

describe('fillX', () => {
  it('spreads unknown points between known ones and puts a last unknown one at the end', () => {
    expect(fillX([null, 100, null, null, 400], 0, 500)).toEqual([50, 100, 200, 300, 400])
    expect(fillX([100, null], 0, 500)).toEqual([100, 500])
    expect(fillX([null, null], 100, 300)).toEqual([200, 300])
  })

  it('never runs backwards past the end', () => {
    expect(fillX([600, null], 0, 500)).toEqual([600, 640])
  })
})

describe('placeLabels', () => {
  const overlap = (a: PlacedLabel, b: PlacedLabel) =>
    a.x < b.x + b.width && b.x < a.x + a.width && a.y < b.y + b.height && b.y < a.y + a.height

  for (const width of [320, 1300]) {
    it(`overlaps nothing on a ${width} px pane`, () => {
      const items: LabelItem[] = [1, 2, 3, 4, 5].map((number) => ({
        number,
        active: number === 2,
        box: { x1: width * 0.6, y1: 100 + number * 4, x2: width * 0.8, y2: 120 + number * 4 },
        width: 130,
        height: 28,
      }))
      const placed = placeLabels(items, { width, height: 400 })
      expect(placed[0]!.number).toBe(2)
      for (const a of placed) {
        expect(a.x).toBeGreaterThanOrEqual(0)
        expect(a.x + a.width).toBeLessThanOrEqual(width)
        for (const b of placed) if (a !== b) expect(overlap(a, b)).toBe(false)
      }
    })
  }

  it('falls back to the number alone, and skips a box out of view', () => {
    const box = { x1: 10, y1: 10, x2: 60, y2: 20 }
    const items: LabelItem[] = [
      { number: 1, active: true, box, width: 80, height: 40 },
      { number: 2, active: false, box: { ...box, x1: 500, x2: 600 }, width: 80, height: 40 },
    ]
    const [only, ...rest] = placeLabels(items, { width: 100, height: 60 })
    expect(only).toMatchObject({ number: 1, compact: true, width: COMPACT })
    expect(rest).toEqual([])
  })
})

describe('fitting the whole map', () => {
  const stages = roadMaps.waiting.stages
  const soon: RoadMapStage[] = [{ ...stages[0]!, window_from: null, window_to: '2027-02-15' }]

  it("needs weekly bars for the owner's map on a phone and on a wide pane", () => {
    for (const width of [320, 1300]) {
      expect(fitTimeframe({ stages, lastTime: now, width, current: '1d' })).toBe('1w')
    }
  })

  it('keeps 4h or 1d for a map that ends in weeks, and leaves 1h for 4h', () => {
    const fit = (current: '1h' | '4h' | '1d') =>
      fitTimeframe({ stages: soon, lastTime: now, width: 1300, current })
    expect(fit('4h')).toBe('4h')
    expect(fit('1d')).toBe('1d')
    expect(fit('1h')).toBe('4h')
  })

  it('shows history before the last bar and the whole map after it', () => {
    const range = fitRange('1w', stages, now, 399)
    const end = 399 + (at('2031-04-01') - now) / TF_SECONDS['1w']
    expect(range.from).toBeLessThan(399)
    expect(range.to).toBeGreaterThan(end)
  })

  it("takes every zone's price, an open end 25% past its edge", () => {
    expect(priceRange(stages)).toEqual({ min: 2_700, max: 126_199.63 * 1.25 })
  })
})
