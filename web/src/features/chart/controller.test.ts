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
  panes: [] as { attachPrimitive: ReturnType<typeof vi.fn> }[],
}))

vi.mock('lightweight-charts', () => {
  const makeSeries = (kind: string): FakeSeries => {
    const times = new Set<number>()
    const s: FakeSeries = {
      kind,
      setData: vi.fn((items: { time: number }[]) => {
        times.clear()
        for (const item of items) times.add(item.time)
      }),
      update: vi.fn((item: { time: number }, historical?: boolean) => {
        if (historical && fake.conflating) {
          throw new Error('Historical updates are not supported when conflation is enabled')
        }
        if (historical && !times.has(item.time)) {
          throw new Error('Cannot update non-existing data point when historicalUpdate is true')
        }
        times.add(item.time)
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
    // 800 px over 5,000 bars is 0.16 px a bar: conflation is on.
    getVisibleLogicalRange: () => (fake.conflating ? { from: 0, to: 5000 } : fake.visibleRange),
    setVisibleLogicalRange: vi.fn(),
    scrollToPosition: vi.fn(),
    scrollPosition: () => 0,
    scrollToRealTime: vi.fn(),
    width: () => 800,
    options: () => ({ barSpacing: 7, minBarSpacing: 0.5 }),
  }
  const pane = () => ({
    setStretchFactor: vi.fn(),
    attachPrimitive: vi.fn(),
    setVisible: vi.fn(),
    setHeight: vi.fn(),
    getHeight: () => fake.paneHeight,
  })
  const panes = [pane(), pane(), pane(), pane()]
  fake.panes = panes
  const chart = {
    addSeries: (def: { kind: string }) => makeSeries(def.kind),
    panes: () => panes,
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
    PriceScaleMode: { Normal: 0, Logarithmic: 1 },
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
    for (const call of candles.update.mock.calls) expect(call[1]).toBe(false)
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

  it('patches an older bar with historical updates while not conflating', () => {
    const { controller, candles, volume, rsiLine } = setup({ volume: true, rsi: true, macd: false })
    controller.setData('k', history, [])
    const last = history.at(-1)!
    const t1 = next(last)
    const t2 = next(t1)
    controller.setData('k', history, [t1, t2])
    for (const s of [candles, volume, rsiLine]) {
      s.setData.mockClear()
      s.update.mockClear()
    }
    controller.setData('k', history, [revised(t1, t1.close + 5), t2])
    expect(candles.setData).not.toHaveBeenCalled()
    expect(volume.setData).not.toHaveBeenCalled()
    expect(rsiLine.setData).not.toHaveBeenCalled()
    expect(candles.update.mock.calls.map((c) => c[1])).toEqual([true])
    expect(volume.update.mock.calls.length).toBeGreaterThan(0)
    for (const call of [...volume.update.mock.calls, ...rsiLine.update.mock.calls]) {
      expect(call[1]).toBe(true)
    }
    const closes = [...history.map((b) => b.close), t1.close + 5, t2.close]
    const expected = rsi(closes)
    expect(rsiLine.update.mock.calls.at(-1)![0].value).toBeCloseTo(expected.at(-1)!, 9)
  })

  it.each([
    ['default panes', { volume: true, rsi: false, macd: false }],
    ['all panes', { volume: true, rsi: true, macd: true }],
  ])('patches an older bar and appends a new one in one sync (%s)', (_name, panes) => {
    const bars = fixtureBars({ count: 300, tf: '1h' })
    const { controller, candles } = setup(panes)
    controller.setData('k', bars, [])
    const t1 = next(bars.at(-1)!)
    const t2 = next(t1)
    controller.setData('k', bars, [t1, t2])
    // The stored t1 differs from the streamed one, and the poll also brings a newer bar.
    expect(() =>
      controller.setData('k', bars, [revised(t1, t1.close + 3), t2, next(t2)]),
    ).not.toThrow()
    expect(candles.update.mock.calls.at(-1)![0].time).toBe(next(t2).time)
    expect(candles.update.mock.calls.at(-1)![1]).toBe(false)
    expect(controller.barCount).toBe(303)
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

describe('ChartController tick throttle', () => {
  it('updates only the candles on a tick, the other series every 5 s and on a new bar', () => {
    vi.useFakeTimers()
    try {
      const { controller, candles, volume, rsiLine, macdLine } = setup({
        volume: true,
        rsi: true,
        macd: true,
      })
      controller.setData('k', history, [])
      const last = history.at(-1)!
      const tick = (n: number) => controller.setData('k', history, [revised(last, last.close + n)])
      const counts = () =>
        [candles, volume, rsiLine, macdLine].map((s) => s.update.mock.calls.length)
      tick(1) // the first tick passes the throttle
      expect(counts()).toEqual([1, 1, 1, 1])
      vi.advanceTimersByTime(1000)
      tick(2)
      vi.advanceTimersByTime(1000)
      tick(3)
      expect(counts()).toEqual([3, 1, 1, 1])
      vi.advanceTimersByTime(3000) // 5 s after the first flush: the last tick is applied
      expect(counts()).toEqual([3, 2, 2, 2])
      const closes = [...history.slice(0, -1).map((b) => b.close), last.close + 3]
      expect(rsiLine.update.mock.calls.at(-1)![0].value).toBeCloseTo(rsi(closes).at(-1)!, 9)
      expect(volume.update.mock.calls.at(-1)![0].value).toBe(last.volume + 7)
      // A new bar closes the old one: everything is pushed at once.
      vi.advanceTimersByTime(500)
      controller.setData('k', history, [revised(last, last.close + 3), next(last)])
      expect(counts()).toEqual([4, 3, 3, 3])
      vi.advanceTimersByTime(10_000)
      expect(counts()).toEqual([4, 3, 3, 3])
    } finally {
      vi.useRealTimers()
    }
  })

  it('does not push to hidden panes, and stops its timer on destroy', () => {
    vi.useFakeTimers()
    try {
      const { controller, volume } = setup({ volume: false, rsi: false, macd: false })
      const base = vi.getTimerCount()
      controller.setData('k', history, [])
      const last = history.at(-1)!
      controller.setData('k', history, [revised(last, last.close + 1)])
      controller.setData('k', history, [revised(last, last.close + 2)])
      expect(vi.getTimerCount()).toBe(base)
      expect(volume.update).not.toHaveBeenCalled()
      const live = setup()
      const liveBase = vi.getTimerCount()
      live.controller.setData('k', history, [])
      live.controller.setData('k', history, [revised(last, last.close + 1)])
      live.controller.setData('k', history, [revised(last, last.close + 2)])
      expect(vi.getTimerCount()).toBe(liveBase + 1)
      live.controller.destroy()
      expect(vi.getTimerCount()).toBe(liveBase)
    } finally {
      vi.useRealTimers()
    }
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

  it('counts every zoom press, also before the chart has drawn the last one', () => {
    const { controller, chart } = setup()
    controller.setData('k', history, [])
    const timeScale = (
      chart.timeScale as unknown as () => Record<string, ReturnType<typeof vi.fn>>
    )()
    timeScale.applyOptions!.mockClear()
    vi.stubGlobal('requestAnimationFrame', () => 1) // the chart has not drawn yet
    controller.act({ type: 'zoom', dir: 1 })
    controller.act({ type: 'zoom', dir: 1 })
    const spacings = timeScale.applyOptions!.mock.calls.map(
      ([options]) => (options as { barSpacing: number }).barSpacing,
    )
    expect(spacings[1]).toBeCloseTo(spacings[0]! * 1.25)
  })

  it('zooms one step from the drawn bars, both ends of the range counted', () => {
    const { controller, chart } = setup()
    controller.setData('k', history, [])
    const timeScale = (
      chart.timeScale as unknown as () => Record<string, ReturnType<typeof vi.fn>>
    )()
    // 800 px hold 100 bars: the range from the first to the last of them is 99 wide.
    timeScale.getVisibleLogicalRange = vi.fn(() => ({ from: 0, to: 99 }))
    timeScale.applyOptions!.mockClear()
    controller.act({ type: 'zoom', dir: 1 })
    expect(timeScale.applyOptions).toHaveBeenCalledWith({ barSpacing: 10 })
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

describe('ChartController time mapping', () => {
  const step = 3600
  it('timeToLogical: exact, between bars, before the first and after the last', () => {
    const { controller } = setup()
    expect(controller.timeToLogical(history[0]!.time)).toBeNull()
    controller.setData('k', history, [])
    const t = (i: number) => history[i]!.time
    expect(controller.timeToLogical(t(10))).toBe(10)
    expect(controller.timeToLogical(t(10) + step / 4)).toBeCloseTo(10.25)
    expect(controller.timeToLogical(t(0) - 5 * step)).toBeCloseTo(-5)
    expect(controller.timeToLogical(t(119) + 2.5 * step)).toBeCloseTo(121.5)
  })

  it('timeToLogical: works a time out again once a bar has come', () => {
    const { controller } = setup()
    const all = fixtureBars({ count: 120, tf: '1h' })
    controller.setData('k', all.slice(20), [])
    expect(controller.timeToLogical(all[30]!.time)).toBe(10)
    controller.setData('k', all, [])
    expect(controller.timeToLogical(all[30]!.time)).toBe(30)
  })

  it('extremeSince: skips spikes and takes the earliest of equal extremes', () => {
    const { controller } = setup()
    const bars = history.map((b) => ({ ...b, high: 100, low: 90 }))
    bars[50] = { ...bars[50]!, high: 200, spike: true }
    bars[60] = { ...bars[60]!, high: 150, low: 80 }
    bars[70] = { ...bars[70]!, high: 150, low: 80 }
    controller.setData('k', bars, [])
    expect(controller.extremeSince(bars[40]!.time, 'high')).toEqual({
      time: bars[60]!.time,
      price: 150,
    })
    expect(controller.extremeSince(bars[40]!.time, 'low')).toEqual({
      time: bars[60]!.time,
      price: 80,
    })
    // From a time inside a bar: that bar counts.
    expect(controller.extremeSince(bars[60]!.time + 10, 'high')?.price).toBe(150)
    expect(controller.extremeSince(bars[61]!.time, 'high')?.time).toBe(bars[70]!.time)
    expect(controller.extremeSince(bars.at(-1)!.time + 10 * step, 'high')).toBeNull()
  })

  it('lastClose is the newest bar close', () => {
    const { controller } = setup()
    expect(controller.lastClose).toBeNull()
    controller.setData('k', history, [])
    expect(controller.lastClose).toBe(history.at(-1)!.close)
  })
})

describe('ChartController hover', () => {
  function crosshair(chart: Record<string, ReturnType<typeof vi.fn>>) {
    return chart.subscribeCrosshairMove!.mock.calls[0]![0] as (p: unknown) => void
  }
  it('mirrors the hovered overlay id and point into the store, and clears it', () => {
    // A frame callback that runs at once and leaves no frame pending.
    vi.stubGlobal('requestAnimationFrame', (cb: () => void) => {
      cb()
      return 0
    })
    const { controller, chart, store } = setup()
    controller.setData('k', history, [])
    const move = crosshair(chart)
    const base = { logical: 10, time: history[10]!.time, paneIndex: 0 }
    move({ ...base, point: { x: 5, y: 6 }, hoveredInfo: { objectId: 'scn|a|w1' } })
    expect(store.getState().hovered).toEqual({ id: 'scn|a|w1', x: 5, y: 6 })
    // Same bar and price, new point on the same object: still tracked.
    move({ ...base, point: { x: 7, y: 6 }, hoveredObjectId: 'scn|a|w1' })
    expect(store.getState().hovered).toEqual({ id: 'scn|a|w1', x: 7, y: 6 })
    const before = store.getState().hovered
    move({ ...base, point: { x: 7, y: 6 }, hoveredObjectId: 'scn|a|w1' })
    expect(store.getState().hovered).toBe(before)
    move({ ...base, point: { x: 7, y: 6 } })
    expect(store.getState().hovered).toBeNull()
    move({ ...base, point: { x: 7, y: 6 }, hoveredObjectId: 42 })
    expect(store.getState().hovered).toBeNull()
    move({ ...base, point: { x: 7, y: 6 }, hoveredObjectId: 'scn|a|inv' })
    controller.clearCursor()
    expect(store.getState().hovered).toBeNull()
  })
})

describe('ChartController layout', () => {
  it('makes volume low on a low screen, and closes it where the price pane would be small', () => {
    const { controller } = setup()
    const volume = fake.panes[1] as unknown as Record<string, ReturnType<typeof vi.fn>>
    controller.setCompactVolume(true)
    expect(volume.setHeight).toHaveBeenLastCalledWith(48)
    expect(volume.setVisible).toHaveBeenLastCalledWith(true)
    controller.setCompactVolume(false)
    fake.paneHeight = 100
    controller.setCompactVolume(true)
    expect(volume.setVisible).toHaveBeenLastCalledWith(false)
  })

  it('keeps the rows of names at the bottom free on the phone scale', () => {
    const { controller, candles } = setup()
    Object.assign(candles.scale, { options: () => ({ mode: 0 }) })
    const spy = vi.spyOn(candles, 'applyOptions')
    controller.setPhoneScale([])
    const provider = spy.mock.calls[0]![0].autoscaleInfoProvider as (original: () => unknown) => {
      margins: { below: number }
    }
    const below = () => provider(() => ({ priceRange: { minValue: 1, maxValue: 2 } })).margins.below
    expect(below()).toBe(34)
    controller.setBottomRow('news', () => 62)
    expect(below()).toBe(62)
    controller.setBottomRow('news', null)
    expect(below()).toBe(34)
  })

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

  it('follows the price pane height without the legend changing', () => {
    const { controller, candles } = setup()
    controller.setLegendBottom(112)
    candles.scale.applyOptions.mockClear()
    const primitive = fake.panes[0]!.attachPrimitive.mock.calls.map(
      (c) => c[0] as { updateAllViews?: () => void },
    ).findLast((p) => p.updateAllViews)!
    primitive.updateAllViews!() // same height: nothing to apply (and no layout loop)
    expect(candles.scale.applyOptions).not.toHaveBeenCalled()
    fake.paneHeight = 280
    primitive.updateAllViews!()
    expect(candles.scale.applyOptions).toHaveBeenLastCalledWith({
      scaleMargins: { top: expect.closeTo(0.4286, 3), bottom: 0.08 },
    })
  })

  it('destroys once', () => {
    const { controller, chart } = setup()
    controller.destroy()
    controller.destroy()
    expect(chart.remove).toHaveBeenCalledTimes(1)
  })
})
