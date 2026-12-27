import { useEffect } from 'react'

import type { Bar } from '@/features/chart/candles'
import { ChartController } from '@/features/chart/controller'
import { MultiTimeframeGrid } from '@/features/mtf/MultiTimeframeGrid'
import { replayDomain } from '@/features/mtf/replay/domain'
import { useReplay } from '@/features/mtf/replay/replayStore'
import type { Timeframe } from '@/lib/contract'
import { queryKeys } from '@/lib/queryKeys'
import { fixtureBars } from '@/test/candles'
import { instruments, resetStores } from '@/test/fixtures'
import { MTF_INSTRUMENT, MTF_TIMEFRAMES } from '@/test/mtfFixtures'
import { Providers } from '@/test/Providers'
import { useUi } from '@/stores/ui'
import preview from '../../../.storybook/preview'

const CME = instruments.find((i) => i.key === MTF_INSTRUMENT)!

/** Bars per timeframe: 50,000 where that much history fits after 1970, all of it where not. */
const COUNTS: Record<Timeframe, number> = {
  '15m': 50_000,
  '1h': 50_000,
  '4h': 50_000,
  '1d': 7_000,
  '1w': 1_000,
}
const NOW = Date.parse('2026-12-21T00:00:00Z') / 1000

export type GridMode = 'pan' | 'crosshair' | 'replayForward' | 'replayBack'

export interface GridBenchResult {
  mode: GridMode
  frames: number
  over25Share: number
  p95: number
  max: number
  /** Replay modes: the steps taken. */
  steps?: number
}

declare global {
  interface Window {
    __gridBench?: { run(options: { seconds?: number; mode: GridMode }): Promise<GridBenchResult> }
  }
}

/**
 * The grid's charts, in the order they first receive data. The story watches the controller
 * class rather than add a hook to the product code for it.
 */
const controllers: ChartController[] = []

function watchControllers() {
  const setData = ChartController.prototype.setData
  const destroy = ChartController.prototype.destroy
  ChartController.prototype.setData = function (this: ChartController, ...args) {
    if (!controllers.includes(this)) controllers.push(this)
    return setData.apply(this, args)
  }
  ChartController.prototype.destroy = function (this: ChartController) {
    const i = controllers.indexOf(this)
    if (i >= 0) controllers.splice(i, 1)
    return destroy.call(this)
  }
  return () => {
    ChartController.prototype.setData = setData
    ChartController.prototype.destroy = destroy
    controllers.length = 0
  }
}

const nextFrame = () => new Promise<number>((resolve) => requestAnimationFrame(resolve))

function frames(ms: number, step: (frame: number) => void): Promise<number[]> {
  return new Promise((resolve) => {
    const deltas: number[] = []
    const begin = performance.now()
    let last = begin
    let frame = 0
    const loop = (now: number) => {
      deltas.push(now - last)
      last = now
      step(frame++)
      if (now - begin < ms) requestAnimationFrame(loop)
      else resolve(deltas.slice(1))
    }
    requestAnimationFrame(loop)
  })
}

function summarise(mode: GridMode, deltas: number[], steps?: number): GridBenchResult {
  const sorted = [...deltas].sort((a, b) => a - b)
  return {
    mode,
    frames: sorted.length,
    over25Share: sorted.filter((d) => d > 25).length / Math.max(1, sorted.length),
    p95: sorted[Math.min(sorted.length - 1, Math.floor(sorted.length * 0.95))] ?? 0,
    max: sorted[sorted.length - 1] ?? 0,
    steps,
  }
}

const BARS = Object.fromEntries(MTF_TIMEFRAMES.map((tf) => [tf, null as Bar[] | null])) as Record<
  Timeframe,
  Bar[] | null
>
const bars = (tf: Timeframe) =>
  (BARS[tf] ??= fixtureBars({ count: COUNTS[tf], tf, volatility: 0.003 }))

/**
 * Registers `window.__gridBench`: with all four charts on screen it pans them together, drives
 * the shared crosshair, and steps replay forward and back at one step a frame. It must run on the
 * real clock (not Playwright's fake one).
 */
function Bench() {
  useEffect(() => {
    const run = async ({ seconds = 4, mode }: { seconds?: number; mode: GridMode }) => {
      useReplay.getState().exit()
      await nextFrame()
      await nextFrame()
      const list = [...controllers]
      if (mode === 'pan') {
        const starts = list.map((c) => c.chart.timeScale().scrollPosition())
        const deltas = await frames(seconds * 1000, (frame) =>
          list.forEach((c, i) =>
            c.chart.timeScale().scrollToPosition(starts[i]! - frame * 2, false),
          ),
        )
        return summarise(mode, deltas)
      }
      if (mode === 'crosshair') {
        // What a moving mouse does on the first chart: a user crosshair move there, after which
        // the other three follow through the grid's hub.
        const first = list[0] as unknown as { onCrosshair: (p: object) => void }
        const total = bars(useUi.getState().timeframe).length
        const deltas = await frames(seconds * 1000, (frame) => {
          first.onCrosshair({
            logical: total - 1 - (frame % 400),
            point: { x: 10, y: 10 },
            paneIndex: 0,
            sourceEvent: {},
          })
        })
        return summarise(mode, deltas)
      }
      // Replay: a step a frame along the step timeframe's domain.
      const stepTf: Timeframe = useUi.getState().timeframe
      const domain = replayDomain(bars(stepTf), stepTf, NOW)
      const store = useReplay.getState()
      store.start(MTF_INSTRUMENT, NOW)
      store.setTime(domain[Math.floor(domain.length / 2)]!)
      await nextFrame()
      await nextFrame()
      const forward = mode === 'replayForward'
      let index = forward ? Math.floor(domain.length / 2) : domain.length - 1
      let steps = 0
      const deltas = await frames(seconds * 1000, () => {
        index += forward ? 1 : -1
        if (index < 0 || index >= domain.length) return
        useReplay.getState().setTime(domain[index]!)
        steps++
      })
      useReplay.getState().exit()
      return summarise(mode, deltas, steps)
    }
    window.__gridBench = { run }
    return () => {
      delete window.__gridBench
    }
  }, [])
  return null
}

function seedBig(client: import('@tanstack/react-query').QueryClient) {
  for (const tf of MTF_TIMEFRAMES) {
    const all = bars(tf)
    client.setQueryData([...queryKeys.candles, MTF_INSTRUMENT, tf, 'history'], {
      pages: [{ bars: all, hasMore: false, oldestTs: null }],
      pageParams: [{ end: null, limit: all.length }],
    })
    client.setQueryData([...queryKeys.candles, MTF_INSTRUMENT, tf, 'recent'], {
      bars: all.slice(-200),
      hasMore: false,
      oldestTs: null,
    })
  }
}

function PerfGrid() {
  return (
    <Providers path="/chart" seed={seedBig}>
      <div className="h-dvh">
        <MultiTimeframeGrid instrument={CME} />
        <Bench />
      </div>
    </Providers>
  )
}

const meta = preview.meta({
  title: 'Chart/Grid performance',
  // The 2 × 2 grid is on the desktop layout only: there is no phone width to check.
  tags: ['desktop-only'],
  component: MultiTimeframeGrid,
  parameters: { layout: 'fullscreen' },
  beforeEach: () => {
    resetStores()
    useReplay.getState().exit()
    useUi.setState({
      instrument: MTF_INSTRUMENT,
      timeframe: '1h',
      layoutMode: 'desktop',
      chartLayout: 'grid',
      showScenarios: false,
      panes: { volume: true, rsi: false, macd: false },
    })
    // Before the story renders: the charts must be seen from their first data.
    return watchControllers()
  },
})

/** Four charts with up to 50,000 bars each. Not screenshotted; `pnpm perf:grid` measures it. */
export const FourCharts = meta.story({ render: () => <PerfGrid /> })
