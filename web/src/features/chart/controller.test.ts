import type { UTCTimestamp } from 'lightweight-charts'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { Bar } from '@/features/chart/candles'
import { createChartStore } from '@/features/chart/chartStore'
import type { ChartColors } from '@/features/chart/colors'
import { ChartController } from '@/features/chart/controller'
import { rsi } from '@/features/chart/indicators'
import { fixtureBars } from '@/test/candles'

// The chart needs a canvas; these tests drive the controller against a recording fake that
// behaves like Lightweight Charts where it matters here: a historical update throws while
// conflation is on (zoomed out).
interface FakeSeries {
  kind: string
  setData: ReturnType<typeof vi.fn>
  update: ReturnType<typeof vi.fn>
  applyOptions: ReturnType<typeof vi.fn>
  scale: { applyOptions: ReturnType<typeof vi.fn>; setAutoScale: ReturnType<typeof vi.fn> }
  [k: string]: unknown
}

const fake = vi.hoisted(() => ({
  conflating: false,
  series: [] as unknown[],
  chart: null as unknown,
  paneHeight: 400,
  visibleRange: { from: 0, to: 50 } as { from: number; to: number } | null,
}))

vi.mock('lightweight-charts', () => {
  const makeSeries = (kind: string): FakeSeries => {
    const s: FakeSeries = {
      kind,
      setData: vi.fn(),
      update: vi.fn((_item: unknown, historical?: boolean) => {
        if (historical && fake.conflating) {
          throw new Error('Historical updates are not supported when conflation is enabled')
        }
      }),
      applyOptions: vi.fn(),
      scale: { applyOptions: vi.fn(), setAutoScale: vi.fn() },
      priceScale: () => s.scale,
      createPriceLine: vi.fn(),
      priceLines: () => [],
      attachPrimitive: vi.fn(),
      detachPrimitive: vi.fn(),
      coordinateToPrice: () => 1,
      barsInLogicalRange: () => ({ barsBefore: 1000, barsAfter: 0 }),
    }
    fake.series.push(s)
    return s
  }
  const timeScale = {
    subscribeVisibleLogicalRangeChange: vi.fn(),
    unsubscribeVisibleLogicalRangeChange: vi.fn(),
    applyOptions: vi.fn(),
    resetTimeScale: vi.fn(),
    getVisibleLogicalRange: () => fake.visibleRange,
    setVisibleLogicalRange: vi.fn(),
    scrollToPosition: vi.fn(),
    scrollPosition: () => 0,
    scrollToRealTime: vi.fn(),
    width: () => 800,
    options: () => ({ barSpacing: 7, minBarSpacing: 0.5 }),
  }
  const pane = () => ({ setStretchFactor: vi.fn(), attachPrimitive: vi.fn(), setVisible: vi.fn() })
  const chart = {
    addSeries: (def: { kind: string }) => makeSeries(def.kind),
    panes: () => [pane(), pane(), pane(), pane()],
    paneSize: () => ({ width: 800, height: fake.paneHeight }),
    timeScale: () => timeScale,
    applyOptions: vi.fn(),
    subscribeCrosshairMove: vi.fn(),
    unsubscribeCrosshairMove: vi.fn(),
    setCrosshairPosition: vi.fn(),
    clearCrosshairPosition: vi.fn(),
    remove: vi.fn(),
  }
  fake.chart = chart
  return {
    createChart: () => chart,
    CandlestickSeries: { kind: 'candles' },
    HistogramSeries: { kind: 'histogram' },
    LineSeries: { kind: 'line' },
    ColorType: { Solid: 'solid' },
    CrosshairMode: { Normal: 0 },
    LineStyle: { Dotted: 1, Dashed: 2 },
    TickMarkType: {},
  }
})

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

function setup(panes = { volume: true, rsi: false, macd: false }) {
  fake.series = []
  fake.conflating = false
  fake.paneHeight = 400
  fake.visibleRange = { from: 0, to: 50 }
  const store = createChartStore()
  const announce = vi.fn()
  const controller = new ChartController({
    container: document.createElement('div'),
    colors,
    config: { decimals: 2, tickSize: 0.01, timeframe: '1h' },
    store,
    onNearStart: vi.fn(),
    onAnnounce: announce,
  })
  controller.setPanes(panes)
  const by = (kind: string, n = 0) =>
    (fake.series as FakeSeries[]).filter((s) => s.kind === kind)[n]!
  return {
    controller,
    store,
    announce,
    chart: fake.chart as Record<string, ReturnType<typeof vi.fn>>,
    candles: by('candles'),
    volume: by('histogram', 0),
    rsiLine: by('line', 0),
    macdLine: by('line', 1),
  }
}

const history = fixtureBars({ count: 120, tf: '1h' })
const revised = (bar: Bar, close = bar.close + 1): Bar => ({
  ...bar,
  close,
  volume: bar.volume + 7,
})
const next = (bar: Bar): Bar => ({ ...bar, time: (bar.time + 3600) as UTCTimestamp })

beforeEach(() => {
  vi.stubGlobal('requestAnimationFrame', (cb: () => void) => {
    cb()
    return 1
  })
})

describe('ChartController patches', () => {
  it('updates the last bar and appends with plain updates', () => {
    const { controller, candles, volume } = setup()
    controller.setData('k', history, [])
    candles.setData.mockClear()
    const last = history.at(-1)!
    controller.setData('k', history, [revised(last), next(last)])
    expect(candles.setData).not.toHaveBeenCalled()
    expect(candles.update).toHaveBeenCalledTimes(2)
    for (const call of candles.update.mock.calls) expect(call[1]).toBeUndefined()
    expect(volume.update).toHaveBeenCalledTimes(2)
  })

  it('reloads the series when an older bar changes, never using a historical update', () => {
    const { controller, candles, volume } = setup()
    controller.setData('k', history, [])
    const last = history.at(-1)!
    const t1 = next(last)
    const t2 = next(t1)
    controller.setData('k', history, [t1, t2])
    candles.setData.mockClear()
    volume.setData.mockClear()
    candles.update.mockClear()
    fake.conflating = true // zoomed out: a historical update would throw
    expect(() => controller.setData('k', history, [revised(t1), t2])).not.toThrow()
    expect(candles.setData).toHaveBeenCalledTimes(1)
    expect(volume.setData).toHaveBeenCalledTimes(1)
    expect(candles.setData.mock.calls[0]![0]).toHaveLength(122)
    expect(candles.update).not.toHaveBeenCalled()
  })

  it('does the same for RSI and MACD, and keeps their values equal to a full computation', () => {
    const { controller, rsiLine, macdLine } = setup({ volume: true, rsi: true, macd: true })
    controller.setData('k', history, [])
    const last = history.at(-1)!
    const t1 = next(last)
    const t2 = next(t1)
    controller.setData('k', history, [t1, t2])
    fake.conflating = true
    rsiLine.setData.mockClear()
    macdLine.setData.mockClear()
    rsiLine.update.mockClear()
    controller.setData('k', history, [revised(t1, t1.close + 5), t2])
    expect(rsiLine.setData).toHaveBeenCalledTimes(1)
    expect(macdLine.setData).toHaveBeenCalledTimes(1)
    expect(rsiLine.update).not.toHaveBeenCalled()
    const closes = [...history.map((b) => b.close), t1.close + 5, t2.close]
    const expected = rsi(closes)
    const sent = rsiLine.setData.mock.calls[0]![0] as { value: number }[]
    expect(sent.at(-1)!.value).toBeCloseTo(expected.at(-1)!, 9)
    expect(sent.at(-2)!.value).toBeCloseTo(expected.at(-2)!, 9)
  })

  it('updates only the tail points of RSI on a tick', () => {
    const { controller, rsiLine } = setup({ volume: false, rsi: true, macd: false })
    controller.setData('k', history, [])
    rsiLine.setData.mockClear()
    const last = history.at(-1)!
    controller.setData('k', history, [revised(last, last.close * 1.01)])
    expect(rsiLine.setData).not.toHaveBeenCalled()
    expect(rsiLine.update).toHaveBeenCalledTimes(1)
    const expected = rsi([...history.slice(0, -1).map((b) => b.close), last.close * 1.01])
    expect(rsiLine.update.mock.calls[0]![0].value).toBeCloseTo(expected.at(-1)!, 9)
  })

  it('does not change the history array it was given', () => {
    const { controller } = setup()
    const copy = [...history]
    controller.setData('k', history, [])
    controller.setData('k', history, [revised(history.at(-1)!)])
    expect(history).toEqual(copy)
  })
})

describe('ChartController cursor', () => {
  it('shows the bar containing the time, without scrolling by default', () => {
    const { controller, chart, store, candles } = setup()
    controller.setData('k', history, [])
    const bar = history[60]!
    controller.showCursorAt(bar.time + 1800)
    expect(chart.setCrosshairPosition).toHaveBeenCalledWith(bar.close, bar.time, candles)
    expect(store.getState().crosshair?.bar.time).toBe(bar.time)
    const timeScale = (
      chart.timeScale as unknown as () => Record<string, ReturnType<typeof vi.fn>>
    )()
    expect(timeScale.setVisibleLogicalRange).not.toHaveBeenCalled()
  })

  it('scrolls only on request, and ignores a time before the first bar', () => {
    const { controller, chart } = setup()
    controller.setData('k', history, [])
    const timeScale = (
      chart.timeScale as unknown as () => Record<string, ReturnType<typeof vi.fn>>
    )()
    controller.showCursorAt(history[100]!.time, { scroll: true })
    expect(timeScale.setVisibleLogicalRange).toHaveBeenCalled()
    chart.setCrosshairPosition!.mockClear()
    controller.showCursorAt(history[0]!.time - 5000)
    expect(chart.setCrosshairPosition).not.toHaveBeenCalled()
  })

  it('moves the reading cursor and announces on arrows, Home and End', () => {
    const { controller, store, announce } = setup()
    controller.setData('k', history, [])
    controller.act({ type: 'home' })
    expect(store.getState().crosshair?.index).toBe(0)
    expect(announce).toHaveBeenCalledTimes(1)
    controller.act({ type: 'cursor', step: 1 })
    expect(store.getState().crosshair?.index).toBe(1)
    controller.act({ type: 'end' })
    expect(store.getState().crosshair?.index).toBe(history.length - 1)
    expect(announce).toHaveBeenCalledTimes(3)
    expect(announce.mock.calls[2]![0]).toContain('close')
  })
})

describe('ChartController layout', () => {
  it('derives the price pane top margin from the legend height', () => {
    const { controller, candles } = setup()
    controller.setLegendBottom(112)
    expect(candles.scale.applyOptions).toHaveBeenLastCalledWith({
      scaleMargins: { top: 0.3, bottom: 0.08 },
    })
    fake.paneHeight = 1000
    controller.setLegendBottom(40)
    const last = candles.scale.applyOptions.mock.calls.at(-1)![0]
    expect(last.scaleMargins.top).toBeCloseTo(0.1, 5)
  })

  it('destroys once', () => {
    const { controller, chart } = setup()
    controller.destroy()
    controller.destroy()
    expect(chart.remove).toHaveBeenCalledTimes(1)
  })
})
