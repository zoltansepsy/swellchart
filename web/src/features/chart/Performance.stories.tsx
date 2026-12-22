import { useEffect, useMemo, useState } from 'react'

import { ChartView } from '@/features/chart/ChartView'
import type { Bar } from '@/features/chart/candles'
import { macd, rsi } from '@/features/chart/indicators'
import { useChart } from '@/features/chart/overlays/hooks'
import { createLiveTailStore } from '@/features/prices/liveTail'
import { fixtureBars } from '@/test/candles'
import { instruments, resetStores } from '@/test/fixtures'
import { useUi } from '@/stores/ui'
import preview from '../../../.storybook/preview'

export interface BenchResult {
  bars: number
  firstSetDataMs: number
  indicatorsMs: number
  prependMs: number
  prependedBars: number
  frames: number
  medianFrameMs: number
  p95FrameMs: number
  framesOver25Ms: number
  /** Frames with the bar spacing under 1 px (conflation on). */
  zoomedOutFrames: number
  zoomedOutMedianFrameMs: number
  zoomedOutP95FrameMs: number
  zoomedOutFramesOver25Ms: number
  /** Live ticks applied during the run. */
  ticks: number
  tickMeanMs: number
  tickMaxMs: number
  longTasks: number
  longTaskMs: number
}

declare global {
  interface Window {
    __chartBench?: { run(options?: { seconds?: number }): Promise<BenchResult> }
  }
}

const BARS = 50_000
const OLDER = 5_000
const all = () => fixtureBars({ count: BARS + OLDER, tf: '15m', volatility: 0.003 })

function percentile(sorted: number[], p: number): number {
  return sorted[Math.min(sorted.length - 1, Math.floor(sorted.length * p))] ?? 0
}

/** Registers `window.__chartBench`: sync timings, then ~5 s of scripted pan and zoom. */
function Bench({ history, older }: { history: readonly Bar[]; older: readonly Bar[] }) {
  const { controller, chart } = useChart()
  const [result, setResult] = useState<BenchResult | null>(null)

  useEffect(() => {
    const run = async ({ seconds = 5 }: { seconds?: number } = {}): Promise<BenchResult> => {
      const closes = history.map((b) => b.close)
      let t = performance.now()
      rsi(closes)
      macd(closes)
      const indicatorsMs = performance.now() - t

      // A full sync with every pane on: candles, volume, RSI and MACD.
      t = performance.now()
      controller.setData('bench-1', [...history], [])
      const firstSetDataMs = performance.now() - t

      const full = [...older, ...history]
      t = performance.now()
      controller.setData('bench-1', full, [])
      const prependMs = performance.now() - t

      const longTasks: number[] = []
      const observer = new PerformanceObserver((list) => {
        for (const entry of list.getEntries()) longTasks.push(entry.duration)
      })
      try {
        observer.observe({ entryTypes: ['longtask'] })
      } catch {
        // Not supported: no long-task numbers.
      }

      // Pan every frame; zoom between 2 and 12 px for the first 40% of the run, ramp down to
      // 0.5 px (conflation: about 2,000 bars per 1,000 px) by 50% and stay there. A live tick
      // arrives every 10 frames (the forming bar changes), and a new bar every 120.
      const time = chart.timeScale()
      const start = time.scrollPosition()
      const frames: { delta: number; spacing: number }[] = []
      const ticks: number[] = []
      let tail = full[full.length - 1]!
      const tick = (frame: number) => {
        if (frame % 120 === 0) {
          tail = { ...tail, time: (tail.time + 900) as Bar['time'], open: tail.close }
        }
        tail = {
          ...tail,
          close: tail.close * (1 + Math.sin(frame) * 0.0005),
          volume: tail.volume + 1,
        }
        const t0 = performance.now()
        controller.setData('bench-1', full, [tail])
        ticks.push(performance.now() - t0)
      }
      await new Promise<void>((resolve) => {
        let last = performance.now()
        const begin = last
        let frame = 0
        const step = (now: number) => {
          const progress = (now - begin) / (seconds * 1000)
          const spacing =
            progress < 0.4
              ? 7 + 5 * Math.sin(frame / 30)
              : progress < 0.5
                ? 0.5 + (3 - 0.5) * (1 - (progress - 0.4) / 0.1)
                : 0.5
          frames.push({ delta: now - last, spacing })
          last = now
          frame++
          time.scrollToPosition(start - frame * 2, false)
          time.applyOptions({ barSpacing: spacing })
          if (frame % 10 === 0) tick(frame)
          if (progress < 1) requestAnimationFrame(step)
          else resolve()
        }
        requestAnimationFrame(step)
      })
      observer.disconnect()

      const stats = (deltas: number[]) => {
        const sorted = [...deltas].sort((a, b) => a - b)
        return {
          frames: sorted.length,
          median: percentile(sorted, 0.5),
          p95: percentile(sorted, 0.95),
          over25: sorted.filter((d) => d > 25).length,
        }
      }
      const overall = stats(frames.slice(1).map((f) => f.delta))
      const out = stats(
        frames
          .slice(1)
          .filter((f) => f.spacing < 1)
          .map((f) => f.delta),
      )
      const r: BenchResult = {
        bars: controller.barCount,
        firstSetDataMs,
        indicatorsMs,
        prependMs,
        prependedBars: older.length,
        frames: overall.frames,
        medianFrameMs: overall.median,
        p95FrameMs: overall.p95,
        framesOver25Ms: overall.over25,
        zoomedOutFrames: out.frames,
        zoomedOutMedianFrameMs: out.median,
        zoomedOutP95FrameMs: out.p95,
        zoomedOutFramesOver25Ms: out.over25,
        ticks: ticks.length,
        tickMeanMs: ticks.reduce((x, y) => x + y, 0) / Math.max(1, ticks.length),
        tickMaxMs: Math.max(0, ...ticks),
        longTasks: longTasks.length,
        longTaskMs: longTasks.reduce((x, y) => x + y, 0),
      }
      setResult(r)
      return r
    }
    window.__chartBench = { run }
    return () => {
      delete window.__chartBench
    }
  }, [controller, chart, history, older])

  return (
    <div className="absolute right-20 bottom-12 z-10 flex max-w-xs flex-col gap-2 rounded-md bg-chart-background/90 p-2 text-xs">
      <button
        type="button"
        className="rounded-md border px-2 py-1"
        onClick={() => void window.__chartBench?.run()}
      >
        Run benchmark
      </button>
      {result && <pre data-testid="bench-result">{JSON.stringify(result, null, 2)}</pre>}
    </div>
  )
}

function FiftyThousand() {
  const panes = useUi((s) => s.panes)
  const data = useMemo(() => {
    const bars = all()
    return { older: bars.slice(0, OLDER), history: bars.slice(OLDER) }
  }, [])
  const [store] = useState(createLiveTailStore)
  return (
    <div className="h-dvh">
      <ChartView
        instrument={instruments[0]!}
        timeframe="15m"
        candles={{
          key: 'perf',
          status: 'success',
          error: null,
          history: data.history,
          recent: [],
          hasOlder: true,
          loadingOlder: false,
          olderError: null,
          loadOlder: () => {},
          retry: () => {},
          refreshRecent: () => {},
        }}
        live={{ store, status: 'unavailable' }}
        panes={panes}
        feedStale={false}
        overlays={<Bench history={data.history} older={data.older} />}
      />
    </div>
  )
}

const meta = preview.meta({
  title: 'Chart/Performance',
  component: ChartView,
  parameters: { layout: 'fullscreen' },
  beforeEach: () => {
    resetStores()
    useUi.setState({
      instrument: instruments[0]!.key,
      timeframe: '15m',
      panes: { volume: true, rsi: true, macd: true },
    })
  },
})

/** 50,000 15m bars with every pane on. Not screenshotted; `pnpm perf:chart` measures it. */
export const FiftyThousandBars = meta.story({ render: () => <FiftyThousand /> })
