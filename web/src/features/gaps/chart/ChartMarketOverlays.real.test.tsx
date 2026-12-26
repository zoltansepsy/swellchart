import type { QueryClient } from '@tanstack/react-query'
import { act, render } from '@testing-library/react'
import type { Logical, UTCTimestamp } from 'lightweight-charts'
import { afterEach, beforeEach, describe, expect, it, vi, type MockInstance } from 'vitest'

import { createChartStore } from '@/features/chart/chartStore'
import type { ChartColors } from '@/features/chart/colors'
import { ChartController } from '@/features/chart/controller'
import { ChartContext, type ChartContextValue } from '@/features/chart/overlays/context'
import { gapKeys, selectGap } from '@/features/gaps/api'
import { ChartMarketOverlays } from '@/features/gaps/chart/ChartMarketOverlays'
import { GapBandPrimitive } from '@/features/gaps/chart/GapBandPrimitive'
import type { Band } from '@/features/gaps/chart/model'
import { useGapNotice } from '@/features/gaps/notice'
import { createInvalidationBatcher } from '@/features/live/invalidate'
import type { Timeframe } from '@/lib/contract'
import type { Gap } from '@/lib/gaps'
import type { Instrument } from '@/lib/market'
import { useUi } from '@/stores/ui'
import { fakeApi } from '@/test/fakeApi'
import { fixtureBars } from '@/test/candles'
import { instruments, resetStores } from '@/test/fixtures'
import { chartGapFixtures, fixtureGap, gapPage, seedGapQueries } from '@/test/gapFixtures'
import { Providers } from '@/test/Providers'
import { drawnBy } from '@/test/realChart'

// The market overlays on the real Lightweight Charts in jsdom (a stub 2D context), the way
// controller.real.test.ts runs the controller.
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

const SPOT = instruments.find((i) => i.key === 'BTCUSDT@binance-spot')!
const CME = instruments.find((i) => i.key === 'BTC@cme-continuous')!
const bars = fixtureBars({ count: 300, tf: '1d' })

beforeEach(() => {
  resetStores()
  useGapNotice.setState({ text: null })
  stubCanvas()
  vi.stubGlobal('requestAnimationFrame', () => 0)
  vi.stubGlobal('cancelAnimationFrame', () => undefined)
})
afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

interface Mounted {
  client: QueryClient
  controller: ChartController
  spots: MockInstance<ChartController['labels']['setSpots']>
  store: ReturnType<typeof createChartStore>
  unmount: () => void
}

function mount(
  o: {
    instrument?: Instrument
    timeframe?: Timeframe
    seed?: (c: QueryClient) => void
    data?: typeof bars
    /** Runs after the chart is built, before the overlays mount. */
    before?: (c: ChartController) => void
  } = {},
): Mounted {
  const { instrument = SPOT, timeframe = '1d' } = o
  const store = createChartStore()
  const container = document.createElement('div')
  Object.defineProperty(container, 'clientWidth', { value: 800 })
  Object.defineProperty(container, 'clientHeight', { value: 600 })
  container.getBoundingClientRect = () => new DOMRect(0, 0, 800, 600)
  document.body.append(container)
  const controller = new ChartController({
    container,
    colors,
    config: { decimals: 2, tickSize: 0.01, timeframe },
    store,
    onNearStart: vi.fn(),
    onAnnounce: vi.fn(),
  })
  controller.setData('k', o.data ?? bars, [])
  store.setState({ ready: true })
  const spots = vi.spyOn(controller.labels, 'setSpots')
  o.before?.(controller)
  const value: ChartContextValue = {
    controller,
    chart: controller.chart,
    candles: controller.candles,
    colors,
    decimals: 2,
    timeframe,
    store,
    readoutSlots: controller.readoutSlots,
    summaryLines: controller.summaryLines,
    marks: controller.marks,
    tags: controller.tags,
    timeToX: (t) => controller.timeToX(t),
  }
  let client!: QueryClient
  const view = render(
    <Providers
      seed={(c) => {
        client = c
        seedGapQueries(c)
        o.seed?.(c)
      }}
    >
      <ChartContext.Provider value={value}>
        <ChartMarketOverlays instrument={instrument} timeframe={timeframe} />
      </ChartContext.Provider>
    </Providers>,
  )
  return {
    client,
    controller,
    spots,
    store,
    unmount: () => {
      view.unmount()
      controller.destroy()
      container.remove()
    },
  }
}

const paths = (calls: { path: string }[]) =>
  calls.map((c) => c.path).filter((p) => p.startsWith('/gaps'))

describe('which gaps a chart asks for', () => {
  it('asks for BTC CME gaps from a spot chart and for its own from a CME chart', async () => {
    const calls = fakeApi({})
    const spot = mount({ instrument: SPOT })
    await vi.waitFor(() => expect(paths(calls).length).toBeGreaterThan(0))
    const cme = paths(calls).find((p) => p.includes('kind=cme_session'))!
    expect(cme).toContain('instrument=BTC%40cme-continuous')
    expect(cme).toContain('tier=primary')
    expect(cme).toContain('hidden=visible')
    expect(cme).toContain('limit=2000')
    spot.unmount()

    calls.length = 0
    const onCme = mount({ instrument: CME })
    await vi.waitFor(() => expect(paths(calls).length).toBeGreaterThan(0))
    expect(paths(calls).some((p) => p.includes('instrument=BTC%40cme-continuous'))).toBe(true)
    // FVGs are not drawn on CME charts.
    expect(paths(calls).some((p) => p.includes('kind=fvg'))).toBe(false)
    onCme.unmount()
  })

  it('asks for FVGs of the chart instrument and timeframe, open and partial only', async () => {
    const calls = fakeApi({})
    const m = mount({ instrument: SPOT, timeframe: '1h' })
    await vi.waitFor(() => expect(paths(calls).some((p) => p.includes('kind=fvg'))).toBe(true))
    const fvg = paths(calls).find((p) => p.includes('kind=fvg'))!
    expect(fvg).toContain('instrument=BTCUSDT%40binance-spot')
    expect(fvg).toContain('tf=1h')
    expect(fvg).toContain('status=open')
    expect(fvg).toContain('status=partial')
    m.unmount()
  })

  it('asks for nothing while G and F are off, and for no FVGs on 1w', async () => {
    const calls = fakeApi({})
    useUi.setState({ showGaps: false, showFvgs: false })
    const off = mount()
    await new Promise((r) => setTimeout(r, 30))
    expect(paths(calls)).toEqual([])
    off.unmount()

    useUi.setState({ showGaps: false, showFvgs: true })
    const week = mount({ timeframe: '1w' })
    await new Promise((r) => setTimeout(r, 30))
    expect(paths(calls)).toEqual([])
    week.unmount()
  })
})

/** The bands of the newest non-empty setBands call of one layer ('gap:' or 'fvg:'). */
const bandsOf = (spy: ReturnType<typeof vi.spyOn>, prefix = 'gap:') => {
  for (let i = spy.mock.calls.length - 1; i >= 0; i--) {
    const bands = spy.mock.calls[i]![0] as readonly Band[]
    if (bands.length > 0 && bands[0]!.id.startsWith(prefix)) return bands
  }
  return [] as readonly Band[]
}

describe('the selected gap', () => {
  const cmeQuery = {
    instrument: ['BTC@cme-continuous'],
    kind: ['cme_session', 'maintenance'] as ('cme_session' | 'maintenance')[],
    tier: ['primary'] as 'primary'[],
    hidden: 'visible' as const,
    limit: 2000,
  }
  const seedList = (c: QueryClient, gaps: Gap[]) =>
    c.setQueryData(gapKeys.list(cmeQuery), gapPage(gaps))

  it('is drawn when the chart query did not return it (a minor gap with the setting off)', () => {
    const { cme } = chartGapFixtures({ bars, tf: '1d', count: 3 })
    const minor = fixtureGap({
      id: 555,
      tier: 'minor',
      kind: 'maintenance',
      formed_at: new Date(bars[bars.length - 20]!.time * 1000).toISOString(),
    })
    const spy = vi.spyOn(GapBandPrimitive.prototype, 'setBands')
    const sel = vi.spyOn(GapBandPrimitive.prototype, 'setSelected')
    const m = mount({
      seed: (c) => {
        seedList(c, cme)
        selectGap(c, minor)
      },
    })
    expect(bandsOf(spy).map((b) => b.id)).toContain('gap:555')
    expect(sel).toHaveBeenLastCalledWith('gap:555')
    m.unmount()
  })

  it('starts between the neighbouring bars when its own bar is missing', () => {
    const gone = bars.length - 20
    const gap = fixtureGap({
      id: 557,
      tier: 'minor',
      kind: 'maintenance',
      formed_at: new Date(bars[gone]!.time * 1000).toISOString(),
    })
    const spy = vi.spyOn(GapBandPrimitive.prototype, 'setBands')
    const m = mount({
      data: bars.filter((_, i) => i !== gone),
      seed: (c) => {
        seedList(c, [])
        selectGap(c, gap)
      },
    })
    const call = spy.mock.calls.findIndex(([b]) => b.some((band) => band.id === 'gap:557'))
    const primitive = spy.mock.contexts[call] as GapBandPrimitive
    const scale = m.controller.chart.timeScale()
    const at = (i: number) => scale.logicalToCoordinate(i as Logical)!
    const x = Math.round((at(gone - 1) + at(gone)) / 2)
    const lefts = drawnBy(primitive)
      .filter((c) => c[0] === 'rect' || c[0] === 'fillRect')
      .map((c) => c[1])
    expect(lefts).toContain(x)
    expect(lefts).not.toContain(0)
    m.unmount()
  })

  it('is drawn without the others once the list is empty, and not drawn for another market', () => {
    const other = fixtureGap({ id: 556, instrument: 'ES@cme-continuous', spot_equivalent: null })
    const spy = vi.spyOn(GapBandPrimitive.prototype, 'setBands')
    const m = mount({
      seed: (c) => {
        seedList(c, [])
        selectGap(c, other)
      },
    })
    expect(bandsOf(spy).map((b) => b.id)).not.toContain('gap:556')
    m.unmount()
  })

  it('draws a selected filled FVG that the open-and-partial query leaves out', () => {
    const fvg = fixtureGap({
      id: 600,
      kind: 'fvg',
      tier: 'minor',
      tf: '1d',
      instrument: SPOT.key,
      status: 'filled',
      fill_pct: 1,
      formed_at: new Date(bars[bars.length - 30]!.time * 1000).toISOString(),
      filled_at: new Date(bars[bars.length - 10]!.time * 1000).toISOString(),
      spot_equivalent: null,
    })
    const spy = vi.spyOn(GapBandPrimitive.prototype, 'setBands')
    const m = mount({
      seed: (c) => {
        c.setQueryData(
          gapKeys.list({
            instrument: [SPOT.key],
            kind: ['fvg'],
            tf: ['1d'],
            status: ['open', 'partial'],
            limit: 2000,
          }),
          gapPage([]),
        )
        selectGap(c, fvg)
      },
    })
    const band = bandsOf(spy, 'fvg:').find((b) => b.id === 'fvg:600')
    expect(band?.style).toBe('filled')
    expect(band?.to).not.toBeNull()
    m.unmount()
  })

  describe('reveal of a gap older than the loaded bars', () => {
    const oldGap = fixtureGap({
      id: 777,
      formed_at: new Date((bars[0]!.time - 10 * 86_400) * 1000).toISOString(),
    })
    const older = fixtureBars({ count: 300, tf: '1d', end: '2025-01-01T00:00:00Z' }).filter(
      (b) => b.time < bars[0]!.time,
    )

    // jsdom has no layout, so the chart reports no visible range: give it one.
    let jumps: ReturnType<typeof vi.spyOn>
    const withRange = (c: ChartController) => {
      vi.spyOn(c.chart.timeScale(), 'getVisibleLogicalRange').mockReturnValue({
        from: 200,
        to: 300,
      } as never)
      jumps = vi.spyOn(c.chart.timeScale(), 'scrollToPosition')
    }

    it('retries after an older page and stops when the gap is in view', () => {
      const m = mount({ seed: (c) => selectGap(c, oldGap), before: withRange })
      // The first attempt ran on mount: the view went to the oldest bar to load a page.
      m.store.setState({ ready: false })
      m.store.setState({ ready: true })
      expect(jumps).toHaveBeenCalled()
      jumps.mockClear()
      // The page arrives: the gap is now inside the loaded bars, so the view scrolls to it once.
      m.controller.setData('k', [...older, ...bars], [])
      expect(jumps).toHaveBeenCalledTimes(1)
      expect(useGapNotice.getState().text).toBeNull()
      m.store.setState({ ready: false })
      m.store.setState({ ready: true })
      expect(jumps).toHaveBeenCalledTimes(1)
      m.unmount()
    })

    it('restores nothing when the reveal never moved the view (unreachable at once)', () => {
      let restore: ReturnType<typeof vi.spyOn>
      const m = mount({
        seed: (c) => selectGap(c, oldGap),
        before: (c) => {
          withRange(c)
          c.setHasOlder(false)
          restore = vi.spyOn(c.chart.timeScale(), 'setVisibleRange')
        },
      })
      expect(jumps).not.toHaveBeenCalled()
      expect(restore!).not.toHaveBeenCalled()
      expect(useGapNotice.getState().text).toBe('This gap formed before the loaded history.')
      m.unmount()
    })

    it('does not restore an earlier view when a later selection is unreachable', () => {
      const inView = fixtureGap({
        id: 779,
        formed_at: new Date(bars[250]!.time * 1000).toISOString(),
      })
      let restore: ReturnType<typeof vi.spyOn>
      const list = gapKeys.list({
        instrument: ['BTC@cme-continuous'],
        kind: ['cme_session', 'maintenance'],
        tier: ['primary'],
        hidden: 'visible',
        limit: 2000,
      })
      const m = mount({
        seed: (c) => selectGap(c, inView),
        before: (c) => {
          withRange(c)
          vi.spyOn(c.chart.timeScale(), 'getVisibleRange').mockReturnValue({
            from: 1,
            to: 2,
          } as never)
          restore = vi.spyOn(c.chart.timeScale(), 'setVisibleRange')
        },
      })
      // The list changes while the first selection is done: the effect runs again.
      act(() => {
        m.client.setQueryData(list, gapPage([inView]))
      })
      act(() => {
        m.controller.setHasOlder(false)
        selectGap(m.client, oldGap)
      })
      expect(restore!).not.toHaveBeenCalled()
      expect(useGapNotice.getState().text).toBe('This gap formed before the loaded history.')
      m.unmount()
    })

    it('puts the view back when the reveal jumped and then found no page', () => {
      let restore: ReturnType<typeof vi.spyOn>
      const m = mount({
        seed: (c) => selectGap(c, oldGap),
        before: (c) => {
          withRange(c)
          vi.spyOn(c.chart.timeScale(), 'getVisibleRange').mockReturnValue({
            from: 1,
            to: 2,
          } as never)
          restore = vi.spyOn(c.chart.timeScale(), 'setVisibleRange')
        },
      })
      expect(jumps).toHaveBeenCalled()
      act(() => {
        m.controller.setHasOlder(false)
        m.store.setState({ ready: false })
        m.store.setState({ ready: true })
      })
      expect(restore!).toHaveBeenCalledWith({ from: 1, to: 2 })
      m.unmount()
    })

    it('stops and keeps the view when no older page exists', () => {
      const m = mount({ seed: (c) => selectGap(c, oldGap), before: withRange })
      m.controller.setHasOlder(false)
      jumps.mockClear()
      act(() => {
        m.store.setState({ ready: false })
        m.store.setState({ ready: true })
      })
      expect(jumps).not.toHaveBeenCalled()
      expect(useGapNotice.getState().text).toBe('This gap formed before the loaded history.')
      m.unmount()
    })

    it('does not page for a gap beyond the 50,000-bar reach', () => {
      const ancient = fixtureGap({ id: 778, formed_at: '1990-01-01T00:00:00Z' })
      const m = mount({
        timeframe: '15m',
        data: fixtureBars({ count: 300, tf: '15m' }),
        seed: (c) => selectGap(c, ancient),
        before: withRange,
      })
      expect(jumps).not.toHaveBeenCalled()
      expect(useGapNotice.getState().text).toBe('This gap formed before the loaded history.')
      m.unmount()
    })
  })
})

describe('the nearest gap’s name and the summary', () => {
  const cmeKey = (inst: Instrument) =>
    inst === SPOT ? { instrument: ['BTC@cme-continuous'] } : { instrument: [inst.key] }
  const seedNear = (inst: Instrument) => (c: QueryClient) => {
    const { cme } = chartGapFixtures({
      bars,
      tf: '1d',
      count: 3,
      cmeKey: 'BTC@cme-continuous',
    })
    c.setQueryData(
      gapKeys.list({
        ...cmeKey(inst),
        kind: ['cme_session', 'maintenance'],
        tier: ['primary'],
        hidden: 'visible',
        limit: 2000,
      }),
      gapPage(cme.map((g) => ({ ...g, status: 'open', filled_at: null, fill_pct: 0 }))),
    )
  }

  it('names the gap approximate on a spot chart and not on the CME chart', () => {
    const names = (instrument: Instrument) => {
      const view = mount({ instrument, seed: seedNear(instrument) })
      const list = view.spots.mock.calls.filter(([o, t]) => o === 'gaps' && t.length > 0)
      view.unmount()
      return list.at(-1)![1].map((spot) => spot.text)
    }
    expect(names(SPOT)[0]).toMatch(/^CME gap .*, ≈[\d,.]+, 0% filled$/)
    expect(names(CME)[0]).toMatch(/^CME gap .*, [\d,.]+, 0% filled$/)
  })

  it('keeps the sentence on the current price, and without a price says no distance', () => {
    const lines: string[] = []
    const m = mount({
      seed: seedNear(SPOT),
      before: (c) => {
        vi.spyOn(c.summaryLines, 'set').mockImplementation((key: string, text: string) => {
          if (key === 'gaps') lines.push(text)
          return c.summaryLines
        })
      },
    })
    const first = lines.at(-1)!
    expect(first).toMatch(/CME gaps on BTC: \d+ open, nearest .*% (above|below) the last price/)
    const last = m.store.getState().latest!
    act(() => {
      m.store.setState({ latest: { ...last, bar: { ...last.bar, close: last.bar.close * 1.2 } } })
    })
    expect(lines.at(-1)).not.toBe(first)
    // A new instrument's chart has no price yet: the old price must not be used.
    act(() => m.store.setState({ ready: false }))
    expect(lines.at(-1)).not.toMatch(/the last price/)
    m.unmount()
  })
})

describe('click and the status line', () => {
  it('selects the clicked band by its hit id', () => {
    const { cme } = chartGapFixtures({ bars, tf: '1d', count: 3 })
    const target = { ...cme[0]!, id: 555 }
    const handlers: ((p: unknown) => void)[] = []
    const m = mount({
      seed: (c) =>
        c.setQueryData(
          gapKeys.list({
            instrument: ['BTC@cme-continuous'],
            kind: ['cme_session', 'maintenance'],
            tier: ['primary'],
            hidden: 'visible',
            limit: 2000,
          }),
          gapPage([target]),
        ),
      before: (c) => {
        const real = c.chart.subscribeClick.bind(c.chart)
        vi.spyOn(c.chart, 'subscribeClick').mockImplementation((h) => {
          handlers.push(h as (p: unknown) => void)
          real(h)
        })
      },
    })
    expect(handlers.length).toBeGreaterThan(0)
    act(() => handlers.forEach((h) => h({ hoveredObjectId: 'gap:555' })))
    expect(useUi.getState().selection).toEqual({ kind: 'gap', id: '555' })
    // Another layer's id does nothing.
    useUi.getState().clearSelection()
    act(() => handlers.forEach((h) => h({ hoveredObjectId: 'scn|1' })))
    expect(useUi.getState().selection).toBeNull()
    m.unmount()
  })

  it('selects the band under the mouse when the click carries no hover info', () => {
    const { cme } = chartGapFixtures({ bars, tf: '1d', count: 3 })
    const target = { ...cme[0]!, id: 556 }
    const handlers: ((p: unknown) => void)[] = []
    const m = mount({
      seed: (c) =>
        c.setQueryData(
          gapKeys.list({
            instrument: ['BTC@cme-continuous'],
            kind: ['cme_session', 'maintenance'],
            tier: ['primary'],
            hidden: 'visible',
            limit: 2000,
          }),
          gapPage([target]),
        ),
      before: (c) => {
        const real = c.chart.subscribeClick.bind(c.chart)
        vi.spyOn(c.chart, 'subscribeClick').mockImplementation((h) => {
          handlers.push(h as (p: unknown) => void)
          real(h)
        })
      },
    })
    // No hoveredInfo and no hoveredObjectId: only ChartState.hovered knows what is under it.
    act(() => m.store.setState({ hovered: { id: 'gap:556', x: 10, y: 10 } }))
    act(() => handlers.forEach((h) => h({})))
    expect(useUi.getState().selection).toEqual({ kind: 'gap', id: '556' })
    m.unmount()
  })

  it('keeps the live region in the page and sets its text afterwards', async () => {
    useGapNotice.setState({ text: 'Showing 1d: this gap formed before the 15m history reaches.' })
    const m = mount()
    const region = document.querySelector('[role="status"]')!
    expect(region).toBeTruthy()
    expect(region.textContent).toBe('')
    await vi.waitFor(() => expect(region.textContent).toContain('Showing 1d'))
    m.unmount()
  })
})

describe('live updates', () => {
  it('redraws the bands when a gap event refreshes the list', async () => {
    const { cme } = chartGapFixtures({ bars, tf: '1d', count: 3 })
    const first = cme.slice(0, 2)
    const second = cme.slice(0, 3)
    let current = first
    const calls = fakeApi({
      'GET /gaps?instrument=BTC%40cme-continuous&kind=cme_session&kind=maintenance&tier=primary&hidden=visible&limit=2000':
        () => [200, gapPage(current)],
    })
    const spy = vi.spyOn(GapBandPrimitive.prototype, 'setBands')
    const m = mount({ seed: (c) => c.removeQueries({ queryKey: gapKeys.lists }) })
    await vi.waitFor(() => expect(bandsOf(spy).length).toBe(2))
    current = second
    const batcher = createInvalidationBatcher(m.client, 0)
    batcher.add('gap')
    batcher.flush()
    await vi.waitFor(() => expect(bandsOf(spy).length).toBe(3))
    expect(calls.filter((c) => c.path.includes('kind=cme_session')).length).toBeGreaterThan(1)
    m.unmount()
  })
})

describe('the refetch after a new bar', () => {
  it('invalidates the FVG list 45 s after the newest bar changes, not for the first bar', async () => {
    vi.useFakeTimers()
    const m = mount({ timeframe: '1h', data: fixtureBars({ count: 300, tf: '1h' }) })
    const spy = vi.spyOn(m.client, 'invalidateQueries')
    const last = m.store.getState().latest!
    m.store.setState({ latest: { ...last, bar: { ...last.bar, close: last.bar.close + 1 } } })
    vi.advanceTimersByTime(60_000)
    expect(spy).not.toHaveBeenCalled()
    m.store.setState({
      latest: { ...last, bar: { ...last.bar, time: (last.bar.time + 3600) as UTCTimestamp } },
    })
    vi.advanceTimersByTime(44_000)
    expect(spy).not.toHaveBeenCalled()
    vi.advanceTimersByTime(2000)
    expect(spy.mock.calls.some(([f]) => JSON.stringify(f?.queryKey).includes('fvg'))).toBe(true)
    vi.useRealTimers()
    m.unmount()
  })
})
