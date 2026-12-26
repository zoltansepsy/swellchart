import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { barsPerCell } from '@/features/news/chart/newsMarks'
import { NewsPrimitive } from '@/features/news/chart/NewsPrimitive'
import { fixtureBars } from '@/test/candles'
import { mark } from '@/test/newsFixtures'
import { realChart, stubCanvas } from '@/test/realChart'

const HOUR = 3600
const bars = fixtureBars({ count: 100, tf: '1h' })
const time = (i: number) => bars[i]!.time as number
const iso = (seconds: number) => new Date(seconds * 1000).toISOString()
let chart: ReturnType<typeof realChart>

beforeEach(() => {
  stubCanvas()
  chart = realChart('1h', bars)
  vi.spyOn(chart.controller.chart, 'paneSize').mockReturnValue({ width: 800, height: 600 })
})
afterEach(() => {
  chart.destroy()
  vi.restoreAllMocks()
})

function news(at: number[], holding = bars) {
  if (holding !== bars) chart.controller.setData('other', holding, [])
  const primitive = new NewsPrimitive(chart.controller, '1h')
  chart.controller.candles.attachPrimitive(primitive)
  primitive.setMarks(at.map((s, i) => mark(i + 1, iso(s))))
  return primitive
}

/** The groups in view as [x of the mark, how many]. */
const groups = (primitive: NewsPrimitive) =>
  primitive.inView().map((g) => [chart.controller.logicalToX(g.bar)!, g.marks.length])

const frame = () => new Promise((resolve) => requestAnimationFrame(resolve))

/** Sets the bar spacing and waits until the chart has it. */
async function zoom(barSpacing: number) {
  chart.controller.chart.timeScale().applyOptions({ barSpacing })
  await frame()
  expect(chart.controller.chart.timeScale().options().barSpacing).toBe(barSpacing)
}

describe('NewsPrimitive', () => {
  it('puts a mark over the bar that holds its time, with the count', () => {
    const [[x, count]] = groups(news([time(80) + 59 * 60])) as [[number, number]]
    expect(x).toBeCloseTo(chart.controller.logicalToX(80)!)
    expect(count).toBe(1)
  })

  it('puts news from a closed market on the next bar, never the one before', () => {
    // Bars 61 to 79 are missing, as over a weekend.
    const gapped = bars.filter((_, i) => i <= 60 || i >= 80)
    const [[x]] = groups(news([time(70)], gapped)) as [[number, number]]
    expect(x).toBeCloseTo(chart.controller.logicalToX(61)!)
  })

  it('lists the groups in view, left to right, and names each by its newest mark', () => {
    const primitive = news([time(80), time(20), time(0) - 4000 * HOUR])
    expect(primitive.inView().map((g) => g.marks[0]!.id)).toEqual([2, 1])
    expect(primitive.marksAt('news:1')!.map((m) => m.id)).toEqual([1])
    expect(primitive.marksAt('gap:1')).toBeNull()
  })

  it('says when the grouping changed, and not for the same one', () => {
    const primitive = news([])
    const told = vi.fn()
    primitive.onGroups = told
    primitive.setMarks([mark(1, iso(time(80)))])
    primitive.updateAllViews()
    primitive.updateAllViews()
    expect(told).toHaveBeenCalledTimes(1)
  })

  it('computes nothing again for the same view', () => {
    const primitive = news([time(80)])
    primitive.updateAllViews()
    const asked = vi.spyOn(chart.controller, 'logicalToX')
    primitive.updateAllViews()
    expect(asked).not.toHaveBeenCalled()
  })

  it.each([3.5, 7, 14, 28])('at %d px a bar, groups the same wherever it is panned', async (px) => {
    // Marks exactly one glyph's room apart: the fit that rounding can tip either way.
    const bars = barsPerCell(px)
    const primitive = news(
      Array.from({ length: Math.min(10, Math.ceil(90 / bars)) }, (_, i) => time(90 - i * bars)),
    )
    const scale = chart.controller.chart.timeScale()
    await zoom(px)
    const seen = new Set<string>()
    for (let step = 0; step < 120; step++) {
      scale.scrollToPosition(-step * 0.137, false)
      await frame() // the library applies a scroll in its next frame
      seen.add(
        primitive
          .inView()
          .map((g) => `${g.marks[0]!.id}×${g.marks.length}`)
          .filter((_, i, all) => i > 0 && i < all.length - 1)
          .join(),
      )
    }
    expect([...seen].every((s) => !s.includes('×2'))).toBe(true)
  })
})
