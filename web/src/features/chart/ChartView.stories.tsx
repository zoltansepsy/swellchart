import { useEffect, useMemo, useState } from 'react'

import { ChartView } from '@/features/chart/ChartView'
import type { Bar } from '@/features/chart/candles'
import {
  useChart,
  useLevels,
  useReadoutSlot,
  useSummaryLine,
} from '@/features/chart/overlays/hooks'
import { ZoneOverlay } from '@/features/chart/overlays/ZoneOverlay'
import type { LevelLabel } from '@/features/chart/overlays/labels/types'
import type { Zone } from '@/features/chart/overlays/ZonePrimitive'
import { createLiveTailStore } from '@/features/prices/liveTail'
import { candlesState, fixtureBars } from '@/test/candles'
import { ChartStory } from '@/test/ChartHarness'
import { instruments, resetStores, withDelay } from '@/test/fixtures'
import { useUi } from '@/stores/ui'
import preview from '../../../.storybook/preview'

const BTC = instruments[0]!
const ES = instruments.find((i) => i.symbol === 'ES')!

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

export const Default = meta.story({ render: () => <ChartStory candles={candlesState(daily)} /> })

export const AllPanes = meta.story({
  beforeEach: seed({ volume: true, rsi: true, macd: true }),
  render: () => <ChartStory candles={candlesState(daily)} />,
})

export const ClosedBarsOnly = meta.story({
  render: () => (
    <ChartStory
      instrument={ES}
      timeframe="15m"
      candles={candlesState(fixtureBars({ count: 400, tf: '15m', start: 5800, volatility: 0.002 }))}
      status="unavailable"
      forming={false}
    />
  ),
})

export const DelayedMarket = meta.story({
  name: 'Delayed market',
  render: () => (
    <ChartStory
      instrument={withDelay(['BTC@cme-continuous']).find((i) => i.key === 'BTC@cme-continuous')}
      timeframe="15m"
      candles={candlesState(fixtureBars({ count: 400, tf: '15m', volatility: 0.002 }))}
      status="unavailable"
      forming={false}
    />
  ),
})

export const SpikeBar = meta.story({
  render: () => (
    <ChartStory candles={candlesState(fixtureBars({ count: 300, tf: '1d', withSpike: true }))} />
  ),
})

export const Loading = meta.story({
  render: () => <ChartStory candles={candlesState([], { status: 'pending' })} forming={false} />,
})

export const Empty = meta.story({
  render: () => <ChartStory candles={candlesState([])} forming={false} />,
})

export const Error = meta.story({
  render: () => (
    <ChartStory
      candles={candlesState([], {
        status: 'error',
        error: new globalThis.Error('Could not load candles'),
      })}
      forming={false}
    />
  ),
})

export const LoadingOlder = meta.story({
  render: () => <ChartStory candles={candlesState(daily, { loadingOlder: true })} />,
})

export const OlderError = meta.story({
  render: () => (
    <ChartStory
      candles={candlesState(daily, { olderError: new globalThis.Error('Network error') })}
    />
  ),
})

/** Overlays are children of the chart: zones, level names, readout slots and a summary line. */
function DemoOverlays({ bars }: { bars: readonly Bar[] }) {
  const { decimals } = useChart()
  const levels = useMemo(() => {
    const recent = bars.slice(-60)
    const lo = Math.min(...recent.map((b) => b.low))
    const hi = Math.max(...recent.map((b) => b.high))
    const r = hi - lo
    const at = (f: number) => Math.round((lo + r * f) * 100) / 100
    const time = (back: number) => bars[bars.length - back]!.time
    // The gap has one price to reach: the area's edge, its name and the legend all give it.
    const gap = at(0.15)
    const zones: Zone[] = [
      {
        id: 'gap',
        from: time(55),
        to: time(20),
        low: gap,
        high: at(0.3),
        tone: 'gap-cme',
      },
      {
        id: 't1',
        from: time(30),
        to: null,
        low: at(0.75),
        high: at(0.88),
        tone: 'target',
      },
    ]
    const named: LevelLabel[] = [
      {
        id: 'inv',
        kind: 'count',
        price: at(0.03),
        text: 'Invalid below',
        short: 'Invalid below',
        tone: 'invalidation',
        rank: 6,
        line: 'dashed',
      },
      {
        id: 'gap',
        kind: 'gap',
        price: gap,
        text: 'CME gap',
        short: 'CME gap',
        tone: 'gap-cme',
        rank: 12,
      },
      {
        id: 't1',
        kind: 'count',
        price: at(0.8),
        text: 'Target 1',
        short: 'Target 1',
        tone: 'target',
        rank: 9,
      },
    ]
    return { zones, named, inv: at(0.03), gap, target: at(0.8) }
  }, [bars])

  useLevels('demo', levels.named)
  useReadoutSlot('invalidation', () => ({ price: levels.inv }))
  useReadoutSlot('target', () => ({ price: levels.target, label: 'Target 1' }))
  useReadoutSlot('gap', () => ({ price: levels.gap }))
  useSummaryLine('demo', `Demo overlays: invalidation at ${levels.inv.toFixed(decimals)}.`)
  return <ZoneOverlay zones={levels.zones} />
}

export const WithOverlays = meta.story({
  render: () => (
    <ChartStory candles={candlesState(daily)} overlays={<DemoOverlays bars={daily} />} />
  ),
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
        candles={candlesState(longHistory)}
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
