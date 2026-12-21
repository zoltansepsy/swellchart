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

      t = performance.now()
      controller.setData('bench-1', [...older, ...history], [])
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

      const time = chart.timeScale()
      const start = time.scrollPosition()
      const deltas: number[] = []
      await new Promise<void>((resolve) => {
        let last = performance.now()
        const begin = last
        let frame = 0
        const step = (now: number) => {
          deltas.push(now - last)
          last = now
          frame++
          time.scrollToPosition(start - frame * 2, false)
          time.applyOptions({ barSpacing: 7 + 5 * Math.sin(frame / 30) - 0 })
          if (now - begin < seconds * 1000) requestAnimationFrame(step)
          else resolve()
        }
        requestAnimationFrame(step)
      })
      observer.disconnect()

      const sorted = deltas.slice(1).sort((a, b) => a - b)
      const r: BenchResult = {
        bars: controller.barCount,
        firstSetDataMs,
        indicatorsMs,
        prependMs,
        prependedBars: older.length,
        frames: sorted.length,
        medianFrameMs: percentile(sorted, 0.5),
        p95FrameMs: percentile(sorted, 0.95),
        framesOver25Ms: sorted.filter((d) => d > 25).length,
        longTasks: longTasks.length,
        longTaskMs: longTasks.reduce((a, b) => a + b, 0),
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
