import { useEffect, useMemo, useState, type ReactNode } from 'react'

import { ChartView } from '@/features/chart/ChartView'
import type { Bar } from '@/features/chart/candles'
import {
  useChart,
  usePriceTags,
  useReadoutSlot,
  useSummaryLine,
} from '@/features/chart/overlays/hooks'
import { ZoneOverlay } from '@/features/chart/overlays/ZoneOverlay'
import type { PriceTag } from '@/features/chart/overlays/types'
import type { Zone } from '@/features/chart/overlays/ZonePrimitive'
import type { CandlesState } from '@/features/chart/useCandles'
import { createLiveTailStore } from '@/features/prices/liveTail'
import type { LiveStatus } from '@/features/prices/useLiveCandles'
import type { Timeframe } from '@/lib/contract'
import type { Instrument } from '@/lib/market'
import { fixtureBars } from '@/test/candles'
import { instruments, resetStores } from '@/test/fixtures'
import { useUi } from '@/stores/ui'
import preview from '../../../.storybook/preview'

const BTC = instruments[0]!
const ES = instruments.find((i) => i.symbol === 'ES')!

function state(history: readonly Bar[], over: Partial<CandlesState> = {}): CandlesState {
  return {
    key: 'story',
    status: 'success',
    error: null,
    history,
    recent: [],
    hasOlder: true,
    loadingOlder: false,
    olderError: null,
    loadOlder: () => {},
    retry: () => {},
    refreshRecent: () => {},
    ...over,
  }
}

interface ChartStoryProps {
  instrument?: Instrument
  timeframe?: Timeframe
  candles: CandlesState
  status?: LiveStatus
  /** Adds a forming bar to the live store, as the stream would. */
  forming?: boolean
  feedStale?: boolean
  overlays?: ReactNode
}

function ChartStory({
  instrument = BTC,
  timeframe = '1d',
  candles,
  status = 'live',
  forming = true,
  feedStale = false,
  overlays,
}: ChartStoryProps) {
  const panes = useUi((s) => s.panes)
  const [store] = useState(() => {
    const s = createLiveTailStore()
    const last = candles.history.at(-1)
    if (forming && last) {
      const step = timeframe === '1d' ? 86_400 : timeframe === '1h' ? 3600 : 900
      s.dispatch({
        type: 'kline',
        bar: {
          ...last,
          time: (last.time + step) as Bar['time'],
          open: last.close,
          high: last.close * 1.004,
          low: last.close * 0.997,
          close: last.close * 1.002,
          spike: false,
        },
      })
    }
    return s
  })
  return (
    <div className="h-dvh">
      <ChartView
        instrument={instrument}
        timeframe={timeframe}
        candles={candles}
        live={{ store, status }}
        panes={panes}
        feedStale={feedStale}
        overlays={overlays}
      />
    </div>
  )
}

const daily = fixtureBars({ count: 300, tf: '1d' })

function seed(
  panes: { volume: boolean; rsi: boolean; macd: boolean } = {
    volume: true,
    rsi: false,
    macd: false,
  },
) {
  return () => {
    resetStores()
    useUi.setState({ instrument: BTC.key, timeframe: '1d', panes })
  }
}

const meta = preview.meta({
  title: 'Chart/ChartView',
  component: ChartView,
  parameters: { layout: 'fullscreen' },
  beforeEach: seed(),
})

export const Default = meta.story({ render: () => <ChartStory candles={state(daily)} /> })

export const AllPanes = meta.story({
  beforeEach: seed({ volume: true, rsi: true, macd: true }),
  render: () => <ChartStory candles={state(daily)} />,
})

export const ClosedBarsOnly = meta.story({
  render: () => (
    <ChartStory
      instrument={ES}
      timeframe="15m"
      candles={state(fixtureBars({ count: 400, tf: '15m', start: 5800, volatility: 0.002 }))}
      status="unavailable"
      forming={false}
    />
  ),
})

export const SpikeBar = meta.story({
  render: () => (
    <ChartStory candles={state(fixtureBars({ count: 300, tf: '1d', withSpike: true }))} />
  ),
})

export const Loading = meta.story({
  render: () => <ChartStory candles={state([], { status: 'pending' })} forming={false} />,
})

export const Empty = meta.story({
  render: () => <ChartStory candles={state([])} forming={false} />,
})

export const Error = meta.story({
  render: () => (
    <ChartStory
      candles={state([], {
        status: 'error',
        error: new globalThis.Error('Could not load candles'),
      })}
      forming={false}
    />
  ),
})

export const LoadingOlder = meta.story({
  render: () => <ChartStory candles={state(daily, { loadingOlder: true })} />,
})

export const OlderError = meta.story({
  render: () => (
    <ChartStory candles={state(daily, { olderError: new globalThis.Error('Network error') })} />
  ),
})

/** Overlays are children of the chart: zones, price tags, readout slots and a summary line. */
function DemoOverlays({ bars }: { bars: readonly Bar[] }) {
  const { decimals } = useChart()
  const levels = useMemo(() => {
    const recent = bars.slice(-60)
    const lo = Math.min(...recent.map((b) => b.low))
    const hi = Math.max(...recent.map((b) => b.high))
    const r = hi - lo
    const at = (f: number) => Math.round((lo + r * f) * 100) / 100
    const time = (back: number) => bars[bars.length - back]!.time
    const zones: Zone[] = [
      {
        id: 'gap',
        from: time(55),
        to: time(20),
        low: at(0.15),
        high: at(0.3),
        tone: 'gap-cme',
        label: 'CME gap',
      },
      {
        id: 't1',
        from: time(30),
        to: null,
        low: at(0.75),
        high: at(0.88),
        tone: 'target',
        label: 'T1 · (3) = 1.618 × (1)',
      },
    ]
    const tags: PriceTag[] = [
      { id: 'inv', price: at(0.03), tone: 'invalidation', label: 'Inv', priority: 40 },
      { id: 'gap', price: at(0.05), tone: 'gap-cme', label: 'Gap', priority: 30 },
      { id: 't1', price: at(0.8), tone: 'target', label: 'T1', priority: 20 },
    ]
    return { zones, tags, inv: at(0.03), gap: at(0.22), target: at(0.8) }
  }, [bars])

  usePriceTags('demo', levels.tags)
  useReadoutSlot('invalidation', () => ({ price: levels.inv }))
  useReadoutSlot('target', () => ({ price: levels.target, label: 'T1' }))
  useReadoutSlot('gap', () => ({ price: levels.gap }))
  useSummaryLine('demo', `Demo overlays: invalidation at ${levels.inv.toFixed(decimals)}.`)
  return <ZoneOverlay zones={levels.zones} />
}

export const WithOverlays = meta.story({
  render: () => <ChartStory candles={state(daily)} overlays={<DemoOverlays bars={daily} />} />,
})

declare global {
  interface Window {
    /** Zooms out below 1 px per bar, then replaces a streamed bar by a stored one. */
    __patchProbe?: () => Promise<string>
  }
}

function PatchProbe({ store }: { store: ReturnType<typeof createLiveTailStore> }) {
  const { chart } = useChart()
  const [result, setResult] = useState('waiting')
  useEffect(() => {
    window.__patchProbe = async () => {
      chart.timeScale().applyOptions({ barSpacing: 0.5 })
      await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))
      const last = longHistory.at(-1)!
      const step = 86_400
      const at = (n: number, close: number): Bar => ({
        ...last,
        time: (last.time + n * step) as Bar['time'],
        close,
        high: Math.max(last.high, close),
      })
      try {
        // T+1 and T+2 stream in; then T+1 is replaced (a stored bar corrects the streamed one):
        // a change to a bar before the last, while zoomed out far enough for conflation.
        store.dispatch({ type: 'kline', bar: at(1, last.close + 10) })
        store.dispatch({ type: 'kline', bar: at(2, last.close + 20) })
        store.dispatch({
          type: 'kline',
          bar: { ...at(1, last.close + 12), volume: last.volume + 5 },
        })
        await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))
        setResult('ok')
        return 'ok'
      } catch (error) {
        const text = `error: ${error instanceof globalThis.Error ? error.message : String(error)}`
        setResult(text)
        return text
      }
    }
    return () => {
      delete window.__patchProbe
    }
  }, [chart, store])
  return (
    <div data-testid="probe-result" className="absolute right-20 bottom-12 z-10 text-xs">
      {result}
    </div>
  )
}

const longHistory = fixtureBars({ count: 3000, tf: '1d' })

function PatchStory() {
  const [store] = useState(createLiveTailStore)
  return (
    <div className="h-dvh">
      <ChartView
        instrument={BTC}
        timeframe="1d"
        candles={state(longHistory)}
        live={{ store, status: 'live' }}
        panes={{ volume: true, rsi: true, macd: true }}
        feedStale={false}
        overlays={<PatchProbe store={store} />}
      />
    </div>
  )
}

/** Not screenshotted: `visual/chart.spec.ts` runs the probe and expects no error. */
export const PatchOlderBarZoomedOut = meta.story({ render: () => <PatchStory /> })
