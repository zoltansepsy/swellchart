import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { fixtureBars } from '@/test/candles'
import { realChart } from '@/test/realChart'

// The real library in jsdom, with a canvas that measures text as 7 px a character, so the price
// scale's width depends on what it has to show.
const CHAR = 7
let charWidth = CHAR
let frames: FrameRequestCallback[] = []
async function paint() {
  for (let i = 0; i < 5; i++) {
    await Promise.resolve()
    const run = frames
    frames = []
    run.forEach((frame) => frame(0))
  }
}

beforeEach(() => {
  charWidth = CHAR
  const context = new Proxy(
    {
      measureText: (s: string) => ({
        width: s.length * charWidth,
        actualBoundingBoxAscent: 8,
        actualBoundingBoxDescent: 2,
      }),
    },
    { get: (t, k) => (k in t ? t[k as keyof typeof t] : () => undefined) },
  )
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(context as never)
  frames = []
  vi.stubGlobal('requestAnimationFrame', (cb: FrameRequestCallback) => frames.push(cb))
  vi.stubGlobal('cancelAnimationFrame', () => undefined)
})
afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

const bars = fixtureBars({ count: 300, tf: '1h', start: 60_000 })
const tag = {
  id: 't',
  price: bars.at(-1)!.close,
  label: 'Invalidation level',
  tone: 'accent' as const,
  priority: 1,
}
const widest = `${tag.label} 00,000.00`.length * CHAR

describe('price tags on the real chart', () => {
  it('widens the price scale for tags set after the last data change, as in replay', async () => {
    const chart = realChart('1h', bars)
    await paint()
    const scale = chart.controller.chart.priceScale('right')
    expect(scale.width()).toBeLessThan(widest)
    chart.controller.tags.set('counts', [tag])
    await paint()
    expect(scale.width()).toBeGreaterThanOrEqual(widest)
    chart.destroy()
  })

  it('asks for no full update when a tick leaves the tags as they are', async () => {
    const chart = realChart('1h', bars)
    chart.controller.tags.set('counts', [tag])
    await paint()
    const update = vi.spyOn(chart.controller.chart, 'applyOptions')
    const last = bars.at(-1)!
    chart.controller.setData('k', bars, [{ ...last, close: last.close + 1 }])
    chart.controller.tags.set('counts', [{ ...tag }])
    await paint()
    expect(update).not.toHaveBeenCalled()
    chart.destroy()
  })

  it('measures the tags again once the real font has loaded', async () => {
    const chart = realChart('1h', bars)
    chart.controller.tags.set('counts', [tag])
    await paint()
    const scale = chart.controller.chart.priceScale('right')
    const fallback = scale.width()
    // The real font is wider than the fallback the first measurements were made with.
    charWidth = 9
    chart.controller.reapplyFont()
    await paint()
    expect(scale.width()).toBeGreaterThan(fallback)
    chart.destroy()
  })
})
