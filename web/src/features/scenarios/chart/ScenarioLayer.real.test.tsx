import type { Scenario } from '@/lib/contract'
import { act, render } from '@testing-library/react'
import type { Logical, UTCTimestamp } from 'lightweight-charts'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { Bar } from '@/features/chart/candles'
import { createChartStore } from '@/features/chart/chartStore'
import type { ChartColors } from '@/features/chart/colors'
import { ChartController } from '@/features/chart/controller'
import { ChartContext, type ChartContextValue } from '@/features/chart/overlays/context'
import { ScenarioLayer } from '@/features/scenarios/chart/ScenarioLayer'
import { WavePrimitive } from '@/features/scenarios/chart/WavePrimitive'
import { useWholeCount } from '@/features/scenarios/chart/wholeCount'
import { Providers } from '@/test/Providers'
import { drawnBy } from '@/test/realChart'
import { fixtureBars } from '@/test/candles'
import { resetStores } from '@/test/fixtures'
import { fixtureScenarios } from '@/test/scenarioFixtures'
import { useUi } from '@/stores/ui'

// The layer on the real Lightweight Charts in jsdom (a stub 2D context), as controller.real.test.ts.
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

const bars = fixtureBars({ count: 300, tf: '1d' })
const scenarios = fixtureScenarios({ bars, tf: '1d' }).slice(0, 5)
const highlighted = scenarios[0]!

let controller: ChartController
let container: HTMLElement

/** Builds the chart, lets `before` hook into it, then renders the layer inside its context. */
function mount(before?: (c: ChartController) => void, data = bars, chosen = highlighted) {
  const store = createChartStore()
  container = document.createElement('div')
  Object.defineProperty(container, 'clientWidth', { value: 800 })
  Object.defineProperty(container, 'clientHeight', { value: 600 })
  container.getBoundingClientRect = () => new DOMRect(0, 0, 800, 600)
  document.body.append(container)
  controller = new ChartController({
    container,
    colors,
    config: { decimals: 2, tickSize: 0.01, timeframe: '1d' },
    store,
    onNearStart: vi.fn(),
    onAnnounce: vi.fn(),
  })
  controller.setData('k', data, [])
  before?.(controller)
  const value: ChartContextValue = {
    controller,
    chart: controller.chart,
    candles: controller.candles,
    colors,
    decimals: 2,
    timeframe: '1d',
    store,
    readoutSlots: controller.readoutSlots,
    summaryLines: controller.summaryLines,
    marks: controller.marks,
    timeToX: (t) => controller.timeToX(t),
  }
  const view = render(
    <Providers>
      <ChartContext.Provider value={value}>
        <ScenarioLayer shown={scenarios} highlighted={chosen} total={8} />
      </ChartContext.Provider>
    </Providers>,
  )
  return { view, store }
}

beforeEach(() => {
  resetStores()
  stubCanvas()
  vi.stubGlobal('requestAnimationFrame', () => 0)
  vi.stubGlobal('cancelAnimationFrame', () => undefined)
})
afterEach(() => {
  controller.destroy()
  container.remove()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

type ClickHandler = Parameters<ChartController['chart']['subscribeClick']>[0]
type ClickParam = Parameters<ClickHandler>[0]

describe('ScenarioLayer on the real library', () => {
  it('selects the count under a click, and ignores clicks on anything else', () => {
    let handler: ClickHandler | undefined
    mount((c) => {
      vi.spyOn(c.chart, 'subscribeClick').mockImplementation((h) => {
        handler = h
      })
    })
    expect(handler).toBeDefined()
    const click = (id: unknown) =>
      act(() => handler!({ hoveredInfo: { objectId: id } } as unknown as ClickParam))
    const id = scenarios[2]!.scenario_id
    click(`scn|${id}|line`)
    expect(useUi.getState().selection).toEqual({ kind: 'scenario', id })
    // A click on another overlay's object, or on nothing, leaves the selection alone.
    useUi.getState().select({ kind: 'scenario', id: scenarios[1]!.scenario_id })
    click('gap|x|y')
    click(undefined)
    expect(useUi.getState().selection).toEqual({
      kind: 'scenario',
      id: scenarios[1]!.scenario_id,
    })
  })

  it('draws a point whose bar is missing between its neighbours', () => {
    const time = Date.parse(highlighted.waves[0]!.end.ts!) / 1000
    const gone = bars.findIndex((b) => b.time === time)
    expect(gone).toBeGreaterThan(0)
    const attached = vi.spyOn(WavePrimitive.prototype, 'attached')
    mount(
      undefined,
      bars.filter((_, i) => i !== gone),
    )
    const primitive = attached.mock.contexts[0] as WavePrimitive
    const scale = controller.chart.timeScale()
    const at = (i: number) => scale.logicalToCoordinate(i as Logical)!
    const x = (at(gone - 1) + at(gone)) / 2
    const xs = drawnBy(primitive)
      .filter((c) => c[0] === 'moveTo' || c[0] === 'lineTo')
      .map((c) => c[1]!)
    expect(xs.some((drawn) => Math.abs(drawn - x) < 0.001)).toBe(true)
    expect(xs).not.toContain(0)
  })

  it('moves the live end when a tick makes a new extreme', () => {
    const setLiveEnds = vi.spyOn(WavePrimitive.prototype, 'setLiveEnds')
    const { store } = mount()
    const before = setLiveEnds.mock.calls.length
    expect(before).toBeGreaterThan(0)
    const last = bars.at(-1)!
    const tick: Bar = {
      ...last,
      time: (last.time + 86_400) as UTCTimestamp,
      high: last.high * 50,
      low: last.low / 50,
    }
    act(() => controller.setData('k', bars, [tick]))
    expect(store.getState().latest?.bar.time).toBe(tick.time)
    expect(setLiveEnds.mock.calls.length).toBeGreaterThan(before)
    expect(setLiveEnds.mock.calls.at(-1)![0].get(highlighted.scenario_id)).toBeDefined()
  })

  it('removes its primitive and click handler when it unmounts', () => {
    let detach: ReturnType<typeof vi.spyOn> | undefined
    let unsubscribe: ReturnType<typeof vi.spyOn> | undefined
    const { view } = mount((c) => {
      detach = vi.spyOn(c.candles, 'detachPrimitive')
      unsubscribe = vi.spyOn(c.chart, 'unsubscribeClick')
    })
    expect(detach).not.toHaveBeenCalled()
    view.unmount()
    expect(detach).toHaveBeenCalledWith(expect.any(WavePrimitive))
    expect(unsubscribe).toHaveBeenCalledTimes(1)
  })
})

describe('the names of a count shown whole', () => {
  it('must be read only while that count is the one drawn', () => {
    let spots: ReturnType<typeof vi.spyOn> | undefined
    mount((c) => {
      spots = vi.spyOn(c.labels, 'setSpots')
    })
    const musts = () => {
      const [, asked] = spots!.mock.lastCall as [string, { must?: boolean }[]]
      return asked.filter((s) => s.must).length
    }
    const ask = (scenario: typeof highlighted) =>
      act(() => {
        useWholeCount.getState().show(scenario)
        useWholeCount.setState({ done: true })
      })
    ask(scenarios[1]!)
    expect(musts()).toBe(0)
    ask(highlighted)
    expect(musts()).toBe(highlighted.waves.length)
    useWholeCount.getState().clear()
  })
})

describe('what the levels say to a grid head', () => {
  const read = (slot: string, ref: number) =>
    [...controller.readoutSlots.getSnapshot().values()].find((e) => e.slot === slot)!.provider(ref)

  /** The newest closed candle, read after the count, at `price`. */
  const closeAt = (store: ReturnType<typeof createChartStore>, price: number) => {
    const time = (Date.parse(highlighted.as_of) / 1000) as UTCTimestamp
    const bar = {
      time,
      open: price,
      high: price,
      low: price,
      close: price,
      volume: 1,
      spike: false,
    }
    vi.spyOn(Date, 'now').mockReturnValue((time + 2 * 86_400) * 1000)
    act(() =>
      store.setState({ latest: { index: 0, bar, prevClose: price, rsi: null, macd: null } }),
    )
  }

  // A count whose wave has touched no target yet: only the last close decides.
  const area = (n: number) => ({
    zone: [n, n + 1] as [number, number],
    basis: [],
    strength: 1,
    confluence: [],
  })
  const up: Scenario = {
    ...highlighted,
    direction: 'up',
    pattern: 'impulse',
    status: 'active',
    waves: highlighted.waves.map((w) => ({ ...w, end: { ...w.end, price: null } })),
    invalidation: { ...highlighted.invalidation, price: 50 },
    targets: [area(110), area(130)] as Scenario['targets'],
  }

  it('give the next target not yet reached, and say when all are', () => {
    const { store } = mount(undefined, bars, up)
    closeAt(store, 100)
    expect(read('target', 100)).toMatchObject({ label: 'Target 1' })
    closeAt(store, 120)
    expect(read('target', 112)).toMatchObject({ label: 'Target 2' })
    closeAt(store, 140)
    expect(read('target', 140)).toMatchObject({ text: 'Targets 1 and 2 already reached' })
  })

  it('say that a broken invalid level is already reached', () => {
    const { store } = mount(undefined, bars, up)
    closeAt(store, 100)
    expect(read('invalidation', 100)).not.toHaveProperty('warn')
    closeAt(store, 40)
    expect(read('invalidation', 40)).toMatchObject({ note: 'already reached', warn: true })
  })
})
