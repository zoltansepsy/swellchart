import { PriceScaleMode, type Logical, type UTCTimestamp } from 'lightweight-charts'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { Bar } from '@/features/chart/candles'
import { createChartStore } from '@/features/chart/chartStore'
import type { ChartColors } from '@/features/chart/colors'
import { ChartController } from '@/features/chart/controller'
import { fixtureBars } from '@/test/candles'
import { realChart } from '@/test/realChart'

// The real Lightweight Charts (no mock) in jsdom with a stub 2D context: the library itself
// rejects a historical update of a time it does not have, which the fake in controller.test.ts
// only imitates.
function stubCanvas() {
  const context = new Proxy(
    { measureText: () => ({ width: 10 }), canvas: null },
    {
      get: (target, key) => (key in target ? target[key as keyof typeof target] : () => undefined),
    },
  )
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(
    context as unknown as CanvasRenderingContext2D,
  )
}

const colors = {
  background: '#000',
  text: '#fff',
  grid: '#111',
  border: '#222',
  crosshair: '#333',
  crosshairLabel: '#444',
  bull: '#0f0',
  bear: '#f00',
  bullFill: '#0f08',
  bearFill: '#f008',
  warning: '#ff0',
  indicator: '#888',
  indicatorSignal: '#777',
  guide: '#666',
  accent: '#00f',
  tone: () => '#abc',
} as ChartColors

const next = (bar: Bar): Bar => ({ ...bar, time: (bar.time + 3600) as UTCTimestamp })

beforeEach(() => {
  stubCanvas()
  // No frames: nothing paints after the chart is removed.
  vi.stubGlobal('requestAnimationFrame', () => 0)
  vi.stubGlobal('cancelAnimationFrame', () => undefined)
})
afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe.each([
  ['default panes', { volume: true, rsi: false, macd: false }],
  ['all panes', { volume: true, rsi: true, macd: true }],
])('ChartController on the real library (%s)', (_name, panes) => {
  it('patches an older bar and appends in one sync without throwing', () => {
    const container = document.createElement('div')
    Object.defineProperty(container, 'clientWidth', { value: 800 })
    Object.defineProperty(container, 'clientHeight', { value: 600 })
    document.body.append(container)
    const controller = new ChartController({
      container,
      colors,
      config: { decimals: 2, tickSize: 0.01, timeframe: '1h' },
      store: createChartStore(),
      onNearStart: vi.fn(),
      onAnnounce: vi.fn(),
    })
    controller.setPanes(panes)
    const bars = fixtureBars({ count: 300, tf: '1h' })
    const t1 = next(bars.at(-1)!)
    const t2 = next(t1)
    controller.setData('k', bars, [])
    controller.setData('k', bars, [t1, t2])
    expect(() =>
      controller.setData('k', bars, [
        { ...t1, volume: t1.volume + 5, close: t1.close + 2 },
        t2,
        next(t2),
      ]),
    ).not.toThrow()
    expect(controller.barCount).toBe(303)
    controller.destroy()
    container.remove()
  })
})

describe('time mapping on the real library', () => {
  it('maps times outside the loaded bars to logical indexes', () => {
    const container = document.createElement('div')
    Object.defineProperty(container, 'clientWidth', { value: 800 })
    Object.defineProperty(container, 'clientHeight', { value: 600 })
    document.body.append(container)
    const controller = new ChartController({
      container,
      colors,
      config: { decimals: 2, tickSize: 0.01, timeframe: '1h' },
      store: createChartStore(),
      onNearStart: vi.fn(),
      onAnnounce: vi.fn(),
    })
    const bars = fixtureBars({ count: 300, tf: '1h' })
    controller.setData('k', bars, [])
    expect(controller.timeToLogical(bars[5]!.time)).toBe(5)
    expect(controller.timeToLogical(bars[0]!.time - 7200)).toBeCloseTo(-2)
    expect(controller.lastClose).toBe(bars.at(-1)!.close)
    controller.destroy()
    container.remove()
  })
})

describe('ChartController on the real library: the price scale and times between bars', () => {
  // These need the library's layout, which runs in a frame.
  beforeEach(() => vi.unstubAllGlobals())
  const frame = () => new Promise((done) => requestAnimationFrame(() => done(null)))
  async function make(tf: '1h' | '1w', scale = 1) {
    const bars = fixtureBars({ count: 300, tf }).map((b) => ({
      ...b,
      open: b.open * scale,
      high: b.high * scale,
      low: b.low * scale,
      close: b.close * scale,
    }))
    const made = realChart(tf, bars)
    await frame()
    await frame()
    return made
  }

  it('gives the x of a fraction of a bar, also far right of the last one', async () => {
    const { controller, destroy } = await make('1h')
    const scale = controller.chart.timeScale()
    scale.setVisibleLogicalRange({ from: 0, to: 600 })
    await frame()
    await frame()
    const at = (i: number) => scale.logicalToCoordinate(i as Logical)!
    expect(at(11)).toBeGreaterThan(at(10))
    expect(controller.logicalToX(10)).toBeCloseTo(at(10))
    expect(controller.logicalToX(10.25)).toBeCloseTo(at(10) + 0.25 * (at(11) - at(10)))
    expect(controller.logicalToX(500.5)!).toBeGreaterThan(controller.logicalToX(299)!)
    destroy()
  })

  it('keeps the prices in order on a logarithmic scale, and holds far prices', async () => {
    const { controller, destroy } = await make('1w', 500)
    controller.setLogScale(true)
    expect(controller.candles.priceScale().options().mode).toBe(PriceScaleMode.Logarithmic)
    // As "Whole map" does: the autoscale takes a primitive's range.
    controller.candles.attachPrimitive({
      autoscaleInfo: () => ({ priceRange: { minValue: 2700, maxValue: 126_199 } }),
    })
    await frame()
    await frame()
    const low = controller.candles.priceToCoordinate(2700)!
    const high = controller.candles.priceToCoordinate(126_199)!
    const height = controller.chart.paneSize(0).height
    expect(low).toBeGreaterThan(high)
    expect(high).toBeGreaterThanOrEqual(0)
    expect(low).toBeLessThanOrEqual(height)
    controller.setLogScale(false)
    expect(controller.candles.priceScale().options().mode).toBe(PriceScaleMode.Normal)
    destroy()
  })
})
