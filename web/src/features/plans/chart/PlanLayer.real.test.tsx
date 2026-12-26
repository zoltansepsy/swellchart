import { act, render } from '@testing-library/react'
import type { Logical } from 'lightweight-charts'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { createChartStore } from '@/features/chart/chartStore'
import type { ChartColors } from '@/features/chart/colors'
import { ChartController } from '@/features/chart/controller'
import { ChartContext, type ChartContextValue } from '@/features/chart/overlays/context'
import { PlanLayer } from '@/features/plans/chart/PlanLayer'
import { PlanPrimitive } from '@/features/plans/chart/PlanPrimitive'
import type { Timeframe } from '@/lib/contract'
import type { Instrument } from '@/lib/market'
import type { Plan } from '@/lib/plans'
import { useUi } from '@/stores/ui'
import { fixtureBars } from '@/test/candles'
import { instruments, resetStores } from '@/test/fixtures'
import { planFromBars, seedPlanQueries } from '@/test/planFixtures'
import { Providers } from '@/test/Providers'
import { drawnBy } from '@/test/realChart'

// The layer on the real Lightweight Charts in jsdom (a stub 2D context), as controller.real.test.ts.
function stubCanvas() {
  const context = new Proxy(
    { measureText: () => ({ width: 10 }), canvas: null },
    { get: (t, key) => (key in t ? t[key as keyof typeof t] : () => undefined) },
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

const PERP = instruments.find((i) => i.key === 'BTCUSDT@bybit-perp')!
const SPOT = instruments.find((i) => i.key === 'BTCUSDT@binance-spot')!
const ES = instruments.find((i) => i.key === 'ES@cme-continuous')!
const bars = fixtureBars({ count: 300, tf: '1h' })
const plan = planFromBars(bars, '1h')

let cleanup = () => {}

type ClickHandler = Parameters<ChartController['chart']['subscribeClick']>[0]
type ClickParam = Parameters<ClickHandler>[0]

function mount(
  instrument: Instrument = PERP,
  {
    shown = plan,
    tf = '1h',
    data = bars,
  }: { shown?: Plan; tf?: Timeframe; data?: typeof bars } = {},
) {
  const store = createChartStore()
  const container = document.createElement('div')
  Object.defineProperty(container, 'clientWidth', { value: 800 })
  Object.defineProperty(container, 'clientHeight', { value: 600 })
  container.getBoundingClientRect = () => new DOMRect(0, 0, 800, 600)
  document.body.append(container)
  const controller = new ChartController({
    container,
    colors,
    config: { decimals: 1, tickSize: 0.1, timeframe: tf },
    store,
    onNearStart: vi.fn(),
    onAnnounce: vi.fn(),
  })
  controller.setData(`${instrument.key}|${tf}`, data, [])
  store.setState({ ready: true })
  // jsdom has no layout, so the chart reports no visible range: one far from the plan's bar.
  vi.spyOn(controller.chart.timeScale(), 'getVisibleLogicalRange').mockReturnValue({
    from: 0,
    to: 50,
  } as never)
  const scroll = vi.spyOn(controller.chart.timeScale(), 'scrollToPosition')
  const attach = vi.spyOn(controller.candles, 'attachPrimitive')
  const detach = vi.spyOn(controller.candles, 'detachPrimitive')
  const clicks = new Set<ClickHandler>()
  vi.spyOn(controller.chart, 'subscribeClick').mockImplementation((h) => void clicks.add(h))
  vi.spyOn(controller.chart, 'unsubscribeClick').mockImplementation((h) => void clicks.delete(h))
  const value: ChartContextValue = {
    controller,
    chart: controller.chart,
    candles: controller.candles,
    colors,
    decimals: 1,
    timeframe: tf,
    store,
    readoutSlots: controller.readoutSlots,
    summaryLines: controller.summaryLines,
    marks: controller.marks,
    tags: controller.tags,
    timeToX: (t) => controller.timeToX(t),
  }
  const view = render(
    <Providers seed={(c) => seedPlanQueries(c, { plans: [shown] })}>
      <ChartContext.Provider value={value}>
        <PlanLayer instrument={instrument} />
      </ChartContext.Provider>
    </Providers>,
  )
  cleanup = () => {
    view.unmount()
    controller.destroy()
    container.remove()
  }
  const attached = () => attach.mock.calls.filter(([p]) => p instanceof PlanPrimitive).length
  return { view, controller, attach, detach, attached, scroll, clicks }
}

// Animation frames are queued and run by hand, in the order asked for, as a browser does.
let frames = new Map<number, FrameRequestCallback>()
let nextFrame = 0
const flush = () =>
  act(() => {
    while (frames.size > 0) {
      const due = [...frames]
      frames = new Map()
      for (const [, run] of due) run(0)
    }
  })

const select = () => {
  act(() => useUi.getState().select({ kind: 'plan', id: String(plan.id) }))
  flush()
}

beforeEach(() => {
  resetStores()
  stubCanvas()
  frames = new Map()
  vi.stubGlobal('requestAnimationFrame', (run: FrameRequestCallback) => {
    frames.set(++nextFrame, run)
    return nextFrame
  })
  vi.stubGlobal('cancelAnimationFrame', (id: number) => void frames.delete(id))
})
afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('PlanLayer on the real library', () => {
  it('draws only the selected plan, with its names and summary', () => {
    const m = mount()
    const set = vi.spyOn(m.controller.labels, 'setLevels')
    expect(m.attached()).toBe(0)
    select()
    expect(m.attached()).toBe(1)
    const levels = set.mock.calls.find(([owner]) => owner === 'plans')![1]
    expect(levels.map((l) => l.text.replace(/,.*/, ''))).toEqual([
      'Plan entry',
      'Plan stop',
      '≈ Plan liquidation',
      'Plan target 1',
      'Plan target 2',
      'Plan target 3',
    ])
    expect(levels[0]?.price).toBe(plan.entry.price.perp)
    expect(m.controller.summaryLines.getSnapshot().get('plans')).toMatch(/^Trade plan 101 drawn/)
  })

  it('scrolls to the plan once per selection, and a click on it keeps the selection', () => {
    const m = mount()
    select()
    expect(m.scroll).toHaveBeenCalledTimes(1)
    const selection = useUi.getState().selection
    act(() => useUi.getState().setInspectorOpen(false))
    // Closing the inspector keeps no selection, so select again for the click.
    act(() => useUi.setState({ selection }))
    act(() => {
      for (const click of m.clicks) {
        click({ hoveredInfo: { objectId: `plan:${plan.id}:stop` } } as unknown as ClickParam)
      }
    })
    expect(useUi.getState().selection).toBe(selection)
    expect(useUi.getState().inspectorOpen).toBe(true)
    expect(m.scroll).toHaveBeenCalledTimes(1)
    select()
    expect(m.scroll).toHaveBeenCalledTimes(2)
  })

  it('draws spot equivalents on the analysed series', () => {
    const m = mount(SPOT)
    const set = vi.spyOn(m.controller.labels, 'setLevels')
    select()
    const levels = set.mock.calls.find(([owner]) => owner === 'plans')![1]
    expect(levels[0]).toMatchObject({ price: plan.entry.price.spot, text: '≈ Plan entry' })
  })

  it.each([
    ['are cached', false],
    ['are still loading', true],
  ])('waits for the new timeframe’s bars when they %s', (_, loading) => {
    const m = mount(PERP)
    // The chart still holds another timeframe's bars, as when "Show on chart" changes it.
    act(() => m.controller.setData('BTCUSDT@bybit-perp|1d', bars.slice(), []))
    flush()
    select()
    expect(m.scroll).not.toHaveBeenCalled()
    const reset = vi.spyOn(m.controller.chart.timeScale(), 'resetTimeScale')
    if (loading) {
      act(() => m.controller.setData('BTCUSDT@bybit-perp|1h', [], []))
      flush()
      expect(m.scroll).not.toHaveBeenCalled()
    }
    act(() => m.controller.setData('BTCUSDT@bybit-perp|1h', bars.slice(), []))
    expect(m.scroll).not.toHaveBeenCalled()
    flush()
    expect(m.scroll).toHaveBeenCalledTimes(1)
    expect(m.scroll.mock.invocationCallOrder[0]).toBeGreaterThan(
      reset.mock.invocationCallOrder.at(-1)!,
    )
  })

  it.each([
    ['follows it to the plan', null, 2],
    ['drops it once the user wheels', new WheelEvent('wheel', { bubbles: true }), 1],
    ['drops it once the user drags', new Event('pointerdown', { bubbles: true }), 1],
    [
      'drops it once the user pans by key',
      new KeyboardEvent('keydown', { key: 'End', bubbles: true }),
      1,
    ],
    ['keeps it on other keys', new KeyboardEvent('keydown', { key: 'Tab', bubbles: true }), 2],
  ])('while the older page loads, %s', (_, event, scrolls) => {
    const m = mount(PERP)
    // Only bars newer than the plan are loaded.
    act(() => {
      m.controller.setData('BTCUSDT@bybit-perp|1h', bars.slice(-10), [])
      m.controller.setHasOlder(true)
    })
    flush()
    select()
    expect(m.scroll).toHaveBeenCalledTimes(1)
    if (event) act(() => void m.controller.chart.chartElement().dispatchEvent(event))
    act(() => m.controller.setData('BTCUSDT@bybit-perp|1h', bars.slice(), []))
    flush()
    expect(m.scroll).toHaveBeenCalledTimes(scrolls)
  })

  it.each([
    ['an open plan', 'proposed' as const],
    ['a dismissed plan', 'dismissed' as const],
  ])('draws %s made between two bars of a higher timeframe between them', (_, status) => {
    const fourHourly = fixtureBars({ count: 300, tf: '4h' })
    // An hour into the 250th 4h bar, ending two hours into the 270th.
    const from = fourHourly[250]!.time + 3600
    const to = fourHourly[270]!.time + 7200
    const iso = (t: number) => new Date(t * 1000).toISOString()
    const shown = planFromBars(fourHourly, '1h', {
      status,
      as_of: iso(from),
      expires_at: iso(to),
      status_changed_at: status === 'dismissed' ? iso(to) : null,
    })
    const m = mount(PERP, { shown, tf: '4h', data: fourHourly })
    select()
    const scale = m.controller.chart.timeScale()
    const at = (i: number) => scale.logicalToCoordinate(i as Logical)!
    const x1 = Math.round(at(250) + 0.25 * (at(251) - at(250)))
    const x2 = at(270) + 0.5 * (at(271) - at(270))
    const primitive = m.attach.mock.calls.find(([p]) => p instanceof PlanPrimitive)![0]
    const calls = drawnBy(primitive)
    // The entry, stop and liquidation lines run from the one time to the other.
    const ends = (name: string) => calls.filter((c) => c[0] === name).map((c) => c[1])
    expect(ends('moveTo')).toEqual([x1, x1, x1])
    expect(ends('lineTo')).toEqual([Math.round(x2), Math.round(x2), Math.round(x2)])
    // And so do the target bands: fill, then the two edges.
    const bands = calls.filter((c) => c[0] === 'fillRect' && c[1] === x1)
    expect(bands.length).toBeGreaterThanOrEqual(3)
    for (const band of bands) expect(Math.abs(band[3]! - (x2 - x1))).toBeLessThanOrEqual(1)
  })

  it('draws nothing on another market', () => {
    const m = mount(ES)
    select()
    expect(m.attached()).toBe(0)
  })

  it('detaches and unsubscribes when it goes away', () => {
    const m = mount()
    select()
    expect(m.clicks.size).toBe(1)
    act(() => useUi.getState().clearSelection())
    expect(m.detach.mock.calls.some(([p]) => p instanceof PlanPrimitive)).toBe(true)
    expect(m.clicks.size).toBe(0)
    expect(m.controller.summaryLines.getSnapshot().get('plans')).toBeUndefined()
  })
})
