import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ReleasePrimitive } from '@/features/context/chart/ReleasePrimitive'
import { BEFORE_TEXT, NewsPrimitive, SINCE_TEXT } from '@/features/news/chart/NewsPrimitive'
import { TrendStripPrimitive } from '@/features/trend/chart/TrendStripPrimitive'
import { fixtureBars } from '@/test/candles'
import { mark } from '@/test/newsFixtures'
import { drawnBy, realChart, stubCanvas } from '@/test/realChart'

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

function news(at: number[], since: number | null = null, holding = bars) {
  if (holding !== bars) chart.controller.setData('other', holding, [])
  const primitive = new NewsPrimitive(chart.controller, '1h')
  primitive.applyColors(chart.context.colors)
  chart.controller.candles.attachPrimitive(primitive)
  primitive.setMarks(
    at.map((s, i) => mark(i + 1, iso(s))),
    since,
  )
  return primitive
}

/** The glyphs' rectangles as [left, top, width, height]; the since tick is 1 px wide. */
const rects = (primitive: NewsPrimitive) =>
  drawnBy(primitive)
    .filter(([method, , , width]) => method === 'fillRect' && width! > 1)
    .map(([, ...args]) => args)

const texts = (primitive: NewsPrimitive) =>
  drawnBy(primitive)
    .filter(([method]) => method === 'fillText')
    .map(([, text]) => text as unknown as string)

const centre = (rect: number[]) => rect[0]! + rect[2]! / 2

const frame = () => new Promise((resolve) => requestAnimationFrame(resolve))

/** Sets the bar spacing and waits until the chart has it. */
async function zoom(barSpacing: number) {
  chart.controller.chart.timeScale().applyOptions({ barSpacing })
  await frame()
  expect(chart.controller.chart.timeScale().options().barSpacing).toBe(barSpacing)
}

describe('NewsPrimitive', () => {
  it('draws a mark over the bar that holds its time, with the count', () => {
    const primitive = news([time(80) + 59 * 60])
    const [glyph] = rects(primitive)
    expect(centre(glyph!)).toBeCloseTo(chart.controller.logicalToX(80)!, -0.5)
    expect(texts(primitive)).toEqual(['1'])
  })

  it('puts news from a closed market on the next bar, never the one before', () => {
    // Bars 61 to 79 are missing, as over a weekend.
    const gapped = bars.filter((_, i) => i <= 60 || i >= 80)
    const [glyph] = rects(news([time(70)], null, gapped))
    expect(centre(glyph!)).toBeCloseTo(chart.controller.logicalToX(61)!, -0.5)
  })

  it('stands above the release names, which stand above the trend strip', () => {
    const releases = new ReleasePrimitive({
      timeToLogical: (t) => chart.controller.timeToLogical(t),
      logicalToX: (i) => chart.controller.logicalToX(i),
    })
    const strip = new TrendStripPrimitive(chart.controller)
    for (const primitive of [releases, strip]) {
      primitive.applyColors(chart.context.colors)
      chart.controller.candles.attachPrimitive(primitive)
    }
    releases.setMarks([{ time: time(80), label: 'CPI', state: 'past' }])
    strip.setSpans([{ from: time(10), to: time(99), level: 'full' }])
    const [label] = drawnBy(releases).filter(([method]) => method === 'fillRect')
    const [bar] = drawnBy(strip).filter(([method]) => method === 'fillRect')
    const [glyph] = rects(news([time(80)]))
    const bottom = (top: number, height: number) => top + height
    expect(bottom(glyph![1]!, glyph![3]!)).toBeLessThan(label![2]!)
    expect(bottom(label![2]!, label![4]!)).toBeLessThan(bar![2]!)
  })

  it('is hit on the glyph and, for a finger, near it', () => {
    const primitive = news([time(80), time(20)])
    const [newest] = rects(primitive)
    const x = centre(newest!)
    const y = newest![1]! + 7
    const hit = primitive.hitTest(x, y)!
    expect(hit).toMatchObject({ externalId: 'news:1', zOrder: 'top', distance: 0 })
    expect(primitive.marksAt(hit.externalId)!.map((m) => m.id)).toEqual([1])
    expect(primitive.hitTest(x, y - 20)).toBeNull()
    expect(primitive.hitTest(x, y - 20, 16)?.externalId).toBe('news:1')
    expect(primitive.marksAt('gap:1')).toBeNull()
  })

  it('lists the glyphs in view, left to right', () => {
    const primitive = news([time(80), time(20), time(0) - 4000 * HOUR])
    expect(primitive.inView().map((g) => g.marks[0]!.id)).toEqual([2, 1])
  })

  it('says where the marks begin, and when all in view is before that', () => {
    expect(texts(news([time(80)], time(60)))).toEqual([SINCE_TEXT, '1'])
    chart.controller.setData('k', bars, [])
    expect(texts(news([], time(99) + 1000 * HOUR))).toEqual([BEFORE_TEXT])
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
    const bars = Math.round(28 / px)
    const primitive = news(Array.from({ length: 10 }, (_, i) => time(90 - i * bars)))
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

  it('writes the start to the right of its line when there is no room on the left', async () => {
    await zoom(14)
    const at = (bar: number) => chart.controller.logicalToX(bar)!
    const first = Math.ceil(chart.controller.chart.timeScale().getVisibleLogicalRange()!.from) + 4
    expect(at(first)).toBeLessThan(120)
    const calls = (primitive: NewsPrimitive) => drawnBy(primitive)
    const free = calls(news([time(95)], time(first)))
    const tick = free.find(([method, , , width]) => method === 'fillRect' && width === 1)!
    const text = free.find(
      ([method, what]) => method === 'fillText' && String(what) === SINCE_TEXT,
    )!
    expect(text[2]).toBeGreaterThan(tick[1]!)
  })

  it('lets the line stand alone when a mark is in the way on the right', async () => {
    await zoom(14)
    const first = Math.ceil(chart.controller.chart.timeScale().getVisibleLogicalRange()!.from) + 4
    expect(texts(news([time(first + 2)], time(first)))).toEqual(['1'])
  })
})
