import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ReleasePrimitive } from '@/features/context/chart/ReleasePrimitive'
import type { StripSpan } from '@/features/trend/chart/strip'
import { TrendStripPrimitive } from '@/features/trend/chart/TrendStripPrimitive'
import { fixtureBars } from '@/test/candles'
import { drawnBy, realChart, stubCanvas } from '@/test/realChart'

const DAY = 86_400
const bars = fixtureBars({ count: 60, tf: '1d' })
let chart: ReturnType<typeof realChart>

beforeEach(() => {
  stubCanvas()
  chart = realChart('1d', bars)
})
afterEach(() => {
  chart.destroy()
  vi.restoreAllMocks()
})

function strip(spans: StripSpan[]) {
  const primitive = new TrendStripPrimitive(chart.controller)
  primitive.applyColors(chart.context.colors)
  chart.controller.candles.attachPrimitive(primitive)
  primitive.setSpans(spans)
  return primitive
}

/** The rectangles as [left, top, width, height]. */
const rects = (primitive: TrendStripPrimitive) =>
  drawnBy(primitive)
    .filter(([method]) => method === 'fillRect')
    .map(([, ...args]) => args)

const time = (i: number) => bars[i]!.time as number

describe('TrendStripPrimitive', () => {
  it('draws one bar of its level per span, from a bar’s left edge to the next span’s', () => {
    const [flat, half, full] = rects(
      strip([
        { from: time(30), to: time(40), level: 'flat' },
        { from: time(40), to: time(50), level: 'half' },
        { from: time(50), to: time(59) + DAY, level: 'full' },
      ]),
    )
    expect([flat![3], half![3], full![3]]).toEqual([2, 4, 7])
    // All stand on the same line, and they meet.
    expect(new Set([flat, half, full].map((r) => r![1]! + r![3]!)).size).toBe(1)
    expect(flat![0]! + flat![2]!).toBeCloseTo(half![0]!)
    expect(flat![0]).toBeCloseTo(chart.controller.logicalToX(29.5)!)
  })

  it('draws nothing before the first bar or past the newest one', () => {
    const [all, ...rest] = rects(
      strip([
        { from: time(0) - 30 * DAY, to: time(0) - 10 * DAY, level: 'full' },
        { from: time(0) - 10 * DAY, to: time(59) + 20 * DAY, level: 'half' },
      ]),
    )
    expect(rest).toEqual([])
    expect(all![0]! + all![2]!).toBeCloseTo(chart.controller.logicalToX(59.5)!)
  })

  it('lies under the release names', () => {
    // As tall as the area `drawnBy` gives the strip.
    vi.spyOn(chart.controller.chart, 'paneSize').mockReturnValue({ width: 800, height: 600 })
    const releases = new ReleasePrimitive({
      timeToLogical: (t) => chart.controller.timeToLogical(t),
      logicalToX: (i) => chart.controller.logicalToX(i),
    })
    releases.applyColors(chart.context.colors)
    chart.controller.candles.attachPrimitive(releases)
    releases.setMarks([{ time: time(45), label: 'CPI', state: 'past' }])
    const [label] = drawnBy(releases).filter(([method]) => method === 'fillRect')
    const [bar] = rects(strip([{ from: time(30), to: time(59), level: 'full' }]))
    const labelBottom = label![2]! + label![4]!
    expect(labelBottom).toBeLessThan(bar![1]!)
  })

  it('computes nothing again for the same view', () => {
    const primitive = strip([{ from: time(30), to: time(40), level: 'flat' }])
    primitive.updateAllViews()
    const asked = vi.spyOn(chart.controller, 'logicalToX')
    primitive.updateAllViews()
    primitive.updateAllViews()
    expect(asked).not.toHaveBeenCalled()
  })
})
