import { act, render } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { createChartStore } from '@/features/chart/chartStore'
import type { ChartColors } from '@/features/chart/colors'
import { ChartController } from '@/features/chart/controller'
import { ChartContext, type ChartContextValue } from '@/features/chart/overlays/context'
import { PriceTagLayer } from '@/features/chart/overlays/priceTags'
import { PlanLayer } from '@/features/plans/chart/PlanLayer'
import { PlanPrimitive } from '@/features/plans/chart/PlanPrimitive'
import type { Instrument } from '@/lib/market'
import { useUi } from '@/stores/ui'
import { fixtureBars } from '@/test/candles'
import { instruments, resetStores } from '@/test/fixtures'
import { planFromBars, seedPlanQueries } from '@/test/planFixtures'
import { Providers } from '@/test/Providers'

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

function mount(instrument: Instrument = PERP) {
  const store = createChartStore()
  const container = document.createElement('div')
  Object.defineProperty(container, 'clientWidth', { value: 800 })
  Object.defineProperty(container, 'clientHeight', { value: 600 })
  document.body.append(container)
  const controller = new ChartController({
    container,
    colors,
    config: { decimals: 1, tickSize: 0.1, timeframe: '1h' },
    store,
    onNearStart: vi.fn(),
    onAnnounce: vi.fn(),
  })
  controller.setData('k', bars, [])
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
    timeframe: '1h',
    store,
    readoutSlots: controller.readoutSlots,
    summaryLines: controller.summaryLines,
    tags: controller.tags,
    timeToX: (t) => controller.timeToX(t),
  }
  const view = render(
    <Providers seed={(c) => seedPlanQueries(c, { plans: [plan] })}>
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

const select = () => act(() => useUi.getState().select({ kind: 'plan', id: String(plan.id) }))

beforeEach(() => {
  resetStores()
  stubCanvas()
  vi.stubGlobal('requestAnimationFrame', () => 0)
  vi.stubGlobal('cancelAnimationFrame', () => undefined)
})
afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('PlanLayer on the real library', () => {
  it('draws only the selected plan, with its tags and summary', () => {
    const set = vi.spyOn(PriceTagLayer.prototype, 'set')
    const m = mount()
    expect(m.attached()).toBe(0)
    select()
    expect(m.attached()).toBe(1)
    const tags = set.mock.calls.find(([owner]) => owner === 'plans')![1]
    expect(tags.map((t) => t.label)).toEqual(['Entry', 'Stop', 'T1', 'Liq'])
    expect(tags[0]?.price).toBe(plan.entry.price.perp)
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
    const set = vi.spyOn(PriceTagLayer.prototype, 'set')
    mount(SPOT)
    select()
    const tags = set.mock.calls.find(([owner]) => owner === 'plans')![1]
    expect(tags[0]).toMatchObject({ price: plan.entry.price.spot, label: 'Entry ≈' })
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
