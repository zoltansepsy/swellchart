import type { QueryClient } from '@tanstack/react-query'
import { useEffect, useMemo, useState } from 'react'

import { PositionLayer } from '@/features/account/chart/PositionLayer'
import { ChartView } from '@/features/chart/ChartView'
import type { Bar } from '@/features/chart/candles'
import { macd, rsi } from '@/features/chart/indicators'
import { useChart, useLevels, useSpots } from '@/features/chart/overlays/hooks'
import type { LevelLabel, SpotLabel } from '@/features/chart/overlays/labels/types'
import { ReleaseLayer } from '@/features/context/chart/ReleaseLayer'
import { NewsLayer } from '@/features/news/chart/NewsLayer'
import { MovesLayer } from '@/features/news/moves/chart/MovesLayer'
import { CME_LOOK, FVG_LOOK } from '@/features/gaps/chart/GapBandPrimitive'
import { GapBandsLayer } from '@/features/gaps/chart/GapBandsLayer'
import { cmeBands, fvgBands } from '@/features/gaps/chart/model'
import { pivotMarks } from '@/features/pivots/chart/model'
import { PlanOverlay } from '@/features/plans/chart/PlanOverlay'
import { PivotLayer } from '@/features/pivots/chart/PivotLayer'
import { stripSpans } from '@/features/trend/chart/strip'
import { TrendStripOverlay } from '@/features/trend/chart/TrendStripOverlay'
import { createLiveTailStore } from '@/features/prices/liveTail'
import { ScenarioLayer } from '@/features/scenarios/chart/ScenarioLayer'
import { position, seedAccount } from '@/test/accountFixtures'
import { mark, newsMarks, seedNewsMarks } from '@/test/newsFixtures'
import { move, seedChartMoves } from '@/test/moveFixtures'
import { fixtureBars } from '@/test/candles'
import { queryKeys } from '@/lib/queryKeys'
import { quietReleases, RELEASES_AS_OF } from '@/test/releaseFixtures'
import { chartGapFixtures, fixturePivots } from '@/test/gapFixtures'
import { Providers } from '@/test/Providers'
import { instruments, resetStores } from '@/test/fixtures'
import { planFromBars } from '@/test/planFixtures'
import { fixtureScenarios } from '@/test/scenarioFixtures'
import { useUi } from '@/stores/ui'
import preview from '../../../.storybook/preview'

export interface FrameStats {
  frames: number
  medianMs: number
  p95Ms: number
  over25Ms: number
}

export interface TickStats {
  count: number
  syncMeanMs: number
  syncMaxMs: number
  paintMeanMs: number
  paintMaxMs: number
}

export interface MarkStats {
  count: number
  totalMs: number
  meanMs: number
  maxMs: number
}

function markStats(name: string): MarkStats {
  const d = performance.getEntriesByName(name, 'measure').map((e) => e.duration)
  const total = d.reduce((x, y) => x + y, 0)
  return {
    count: d.length,
    totalMs: total,
    meanMs: d.length ? total / d.length : 0,
    maxMs: Math.max(0, ...d),
  }
}

export interface BenchResult {
  panes: 'default' | 'all'
  bars: number
  firstSetDataMs: number
  indicatorsMs: number
  prependMs: number
  prependedBars: number
  /** Panning and zooming, no live ticks: the frames after the first. */
  pan: FrameStats
  /** The part of it under 1 px a bar (conflation on). */
  panZoomedOut: FrameStats
  /**
   * Live ticks on a still view. `sync` is `setData` itself; `paint` is the frame that draws it
   * (the draw is requested during `setData` and runs at the start of the next frame, so the
   * frame the tick runs in measures only `sync`). `forming` ticks touch only the candles;
   * `full` ticks (the first, and each new bar) push every series.
   */
  tick: { forming: TickStats; full: TickStats }
  /** The scenario layer's own cost during the pan run (User Timing); null without the layer. */
  scenarioMarks: { updateAllViews: MarkStats; draw: MarkStats } | null
  /** The plan overlay's own cost during the pan run; null without it. */
  planMarks: { updateAllViews: MarkStats; draw: MarkStats } | null
  /** The label layer's own cost during the pan run; null without it. */
  labelMarks: { updateAllViews: MarkStats; draw: MarkStats } | null
  /** A stored bar replacing an older one: sync time and the frame that drew it. */
  olderPatch: {
    notConflatedSyncMs: number
    notConflatedFrameMs: number
    conflatedSyncMs: number
    conflatedFrameMs: number
  }
  longTasks: number
  longTaskMs: number
}

type Panes = 'default' | 'all'

declare global {
  interface Window {
    __chartBench?: {
      run(options?: { seconds?: number; panes?: Panes }): Promise<BenchResult>
      /**
       * The pan and zoom of `run` alone, or a still view for the pointer to drag, for a profile.
       * `setUp` loads the bars first, so that the profile holds frames only.
       */
      /** 5,000 bars all in view, as "show the whole count" leaves them, panned back and forth. */
      wholeView(seconds: number): Promise<{ bars: number; visible: number; pan: FrameStats }>
      profile: {
        setUp(panes: Panes): Promise<void>
        pan(seconds: number): Promise<number>
        watch(seconds: number): Promise<number>
      }
    }
  }
}

const BARS = 50_000
const OLDER = 5_000
const all = () => fixtureBars({ count: BARS + OLDER, tf: '15m', volatility: 0.003 })

function percentile(sorted: number[], p: number): number {
  return sorted[Math.min(sorted.length - 1, Math.floor(sorted.length * p))] ?? 0
}

function stats(deltas: number[]): FrameStats {
  const sorted = [...deltas].sort((x, y) => x - y)
  return {
    frames: sorted.length,
    medianMs: percentile(sorted, 0.5),
    p95Ms: percentile(sorted, 0.95),
    over25Ms: sorted.filter((d) => d > 25).length,
  }
}

function tickStats(samples: { sync: number; paint: number }[]): TickStats {
  const done = samples.filter((x) => !Number.isNaN(x.paint))
  const mean = (xs: number[]) => xs.reduce((x, y) => x + y, 0) / Math.max(1, xs.length)
  return {
    count: done.length,
    syncMeanMs: mean(done.map((x) => x.sync)),
    syncMaxMs: Math.max(0, ...done.map((x) => x.sync)),
    paintMeanMs: mean(done.map((x) => x.paint)),
    paintMaxMs: Math.max(0, ...done.map((x) => x.paint)),
  }
}

const nextFrame = () => new Promise<number>((resolve) => requestAnimationFrame(resolve))

/** Calls `step(frame, delta)` on every animation frame for `ms`. */
function frames(ms: number, step: (frame: number, delta: number) => void): Promise<void> {
  return new Promise((resolve) => {
    const begin = performance.now()
    let last = begin
    let frame = 0
    const loop = (now: number) => {
      step(frame++, now - last)
      last = now
      if (now - begin < ms) requestAnimationFrame(loop)
      else resolve()
    }
    requestAnimationFrame(loop)
  })
}

let runs = 0

/**
 * Registers `window.__chartBench`: sync timings, then a pan/zoom run without ticks, a run of live
 * ticks on a still view, and an older-bar patch with and without conflation. It must run on the
 * real clock (not Playwright's fake one): frame times are the point.
 */
function Bench({
  history,
  older,
  withCounts,
}: {
  history: readonly Bar[]
  older: readonly Bar[]
  withCounts: boolean
}) {
  const { controller, chart } = useChart()
  const [result, setResult] = useState<BenchResult | null>(null)

  useEffect(() => {
    // Pan every frame; zoom between 2 and 12 px for the first 40% of the run, ramp down to
    // 0.5 px (conflation: about 2,000 bars per 1,000 px) by 50% and stay there. Bar spacing is
    // only set when it changes, as a real pan does not touch it.
    const scriptedPan = async (seconds: number) => {
      const time = chart.timeScale()
      const start = time.scrollPosition()
      performance.clearMeasures()
      const deltas: { delta: number; spacing: number }[] = []
      const begin = performance.now()
      let applied = -1
      await frames(seconds * 1000, (frame, delta) => {
        const progress = (performance.now() - begin) / (seconds * 1000)
        const spacing =
          progress < 0.4
            ? 7 + 5 * Math.sin(frame / 30)
            : progress < 0.5
              ? 0.5 + (3 - 0.5) * (1 - (progress - 0.4) / 0.1)
              : 0.5
        deltas.push({ delta, spacing })
        time.scrollToPosition(start - frame * 2, false)
        if (Math.abs(spacing - applied) > 0.005) {
          time.applyOptions({ barSpacing: spacing })
          applied = spacing
        }
      })
      return deltas
    }

    const setUp = async (panes: Panes) => {
      useUi.setState({
        panes:
          panes === 'all'
            ? { volume: true, rsi: true, macd: true }
            : { volume: true, rsi: false, macd: false },
      })
      await nextFrame()
      await nextFrame()
      controller.setData(`bench-${++runs}`, [...older, ...history], [])
      await nextFrame()
      await nextFrame()
    }

    const run = async ({
      seconds = 4,
      panes = 'all',
    }: { seconds?: number; panes?: 'default' | 'all' } = {}): Promise<BenchResult> => {
      const key = `bench-${++runs}`
      useUi.setState({
        panes:
          panes === 'all'
            ? { volume: true, rsi: true, macd: true }
            : { volume: true, rsi: false, macd: false },
      })
      await nextFrame()
      await nextFrame()

      const closes = history.map((b) => b.close)
      let t = performance.now()
      rsi(closes)
      macd(closes)
      const indicatorsMs = performance.now() - t

      t = performance.now()
      controller.setData(key, [...history], [])
      const firstSetDataMs = performance.now() - t

      const full = [...older, ...history]
      t = performance.now()
      controller.setData(key, full, [])
      const prependMs = performance.now() - t
      await nextFrame()

      const time = chart.timeScale()
      const longTasks: number[] = []
      const observer = new PerformanceObserver((list) => {
        for (const entry of list.getEntries()) longTasks.push(entry.duration)
      })
      try {
        observer.observe({ entryTypes: ['longtask'] })
      } catch {
        // Not supported: no long-task numbers.
      }

      const deltas = await scriptedPan(seconds)
      const pan = stats(deltas.slice(1).map((f) => f.delta))
      const scenarioMarks = withCounts
        ? {
            updateAllViews: markStats('scenario:updateAllViews'),
            draw: markStats('scenario:draw'),
          }
        : null
      const planMarks = withCounts
        ? { updateAllViews: markStats('plan:updateAllViews'), draw: markStats('plan:draw') }
        : null
      const labelMarks = withCounts
        ? { updateAllViews: markStats('labels:updateAllViews'), draw: markStats('labels:draw') }
        : null
      const panZoomedOut = stats(
        deltas
          .slice(1)
          .filter((f) => f.spacing < 1)
          .map((f) => f.delta),
      )

      // Live ticks on a still view, at 3 px a bar: every 30 frames the forming bar changes (a new
      // bar every 4th tick). The first tick pushes every series; later ones only the candles,
      // until the throttle (5 s) lets the others follow.
      time.applyOptions({ barSpacing: 3 })
      controller.goToNewest()
      await nextFrame()
      // The streamed bars, as the live tail store holds them: the forming bar is the last.
      let tails: Bar[] = [full[full.length - 1]!]
      const samples: { sync: number; paint: number; full: boolean; frame: number }[] = []
      let first = true
      await frames(7000, (frame, delta) => {
        // `delta` is the previous frame's length: the draw a tick requested in frame k is frame
        // k + 1, whose length arrives in frame k + 2.
        const last = samples[samples.length - 1]
        if (last && Number.isNaN(last.paint) && frame === last.frame + 2) last.paint = delta
        if (frame % 30 !== 10) return
        const forming = tails[tails.length - 1]!
        if (frame % 120 === 10) {
          tails = [
            ...tails,
            { ...forming, time: (forming.time + 900) as Bar['time'], open: forming.close },
          ]
        }
        const now = tails[tails.length - 1]!
        tails = [
          ...tails.slice(0, -1),
          { ...now, close: now.close * (1 + Math.sin(frame) * 0.0005), volume: now.volume + 1 },
        ]
        const t0 = performance.now()
        controller.setData(key, full, tails)
        samples.push({
          sync: performance.now() - t0,
          paint: NaN,
          full: first || frame % 120 === 10,
          frame,
        })
        first = false
      })

      // A stored bar replacing an older one (as when the closed bar arrives from the server).
      const patchOlder = async (spacing: number) => {
        time.applyOptions({ barSpacing: spacing })
        await nextFrame()
        await nextFrame()
        const target = tails.length - 3
        tails = tails.map((b, i) => (i === target ? { ...b, close: b.close * 1.001 } : b))
        const t0 = performance.now()
        controller.setData(key, full, tails)
        const syncMs = performance.now() - t0
        const frameStart = performance.now()
        await nextFrame()
        return { syncMs, frameMs: performance.now() - frameStart }
      }
      const open = await patchOlder(3)
      const closed = await patchOlder(0.5)
      observer.disconnect()

      const r: BenchResult = {
        panes,
        bars: controller.barCount,
        firstSetDataMs,
        indicatorsMs,
        prependMs,
        prependedBars: older.length,
        pan,
        panZoomedOut,
        scenarioMarks,
        planMarks,
        labelMarks,
        tick: {
          forming: tickStats(samples.filter((x) => !x.full)),
          full: tickStats(samples.filter((x) => x.full)),
        },
        olderPatch: {
          notConflatedSyncMs: open.syncMs,
          notConflatedFrameMs: open.frameMs,
          conflatedSyncMs: closed.syncMs,
          conflatedFrameMs: closed.frameMs,
        },
        longTasks: longTasks.length,
        longTaskMs: longTasks.reduce((x, y) => x + y, 0),
      }
      setResult(r)
      return r
    }
    const wholeView = async (seconds: number) => {
      await setUp('default')
      const bars = history.slice(-5000)
      controller.setData(`bench-${++runs}`, bars, [])
      await nextFrame()
      controller.showSpan(-200, bars.length + 600)
      await nextFrame()
      await nextFrame()
      const time = chart.timeScale()
      const range = time.getVisibleLogicalRange()!
      const start = time.scrollPosition()
      const deltas: number[] = []
      await frames(seconds * 1000, (frame, delta) => {
        deltas.push(delta)
        time.scrollToPosition(start - 400 * (1 - Math.cos(frame / 30)), false)
      })
      return { bars: bars.length, visible: range.to - range.from, pan: stats(deltas.slice(1)) }
    }
    window.__chartBench = {
      run,
      wholeView,
      profile: {
        setUp,
        pan: async (seconds) => (await scriptedPan(seconds)).length,
        watch: async (seconds) => {
          let count = 0
          await frames(seconds * 1000, () => count++)
          return count
        },
      },
    }
    return () => {
      delete window.__chartBench
    }
  }, [controller, chart, history, older, withCounts])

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

/** 300 CME gaps, 200 FVGs and the latest 1,000 pivots over the bars, as the market overlays draw them. */
function PerfMarketOverlays({
  bars,
  gaps,
  pivots,
}: {
  bars: readonly Bar[]
  gaps: boolean
  pivots: boolean
}) {
  const { decimals } = useChart()
  const data = useMemo(() => {
    const { cme, fvgs } = chartGapFixtures({ bars, tf: '15m', count: 300, fvgCount: 200 })
    const pivots = fixturePivots(bars, '15m').levels[0]!
    return {
      cme: cmeBands(cme, { tf: '15m', approximate: true, decimals }),
      cmeById: new Map(cme.map((g) => [g.id, g])),
      fvgs: fvgBands(fvgs, { tf: '15m', decimals }),
      fvgById: new Map(fvgs.map((g) => [g.id, g])),
      marks: pivotMarks({ ...pivots, pivots: pivots.pivots.slice(-1000) }),
    }
  }, [bars, decimals])
  return (
    <>
      {gaps && (
        <>
          <GapBandsLayer
            owner="fvgs"
            look={FVG_LOOK}
            bands={data.fvgs}
            gaps={data.fvgById}
            primary={false}
            summary={null}
          />
          <GapBandsLayer
            owner="gaps"
            look={CME_LOOK}
            bands={data.cme}
            gaps={data.cmeById}
            primary
            summary={null}
          />
        </>
      )}
      {pivots && <PivotLayer marks={data.marks} summary={null} />}
    </>
  )
}

/**
 * 40 level labels and 20 spot labels asked for, as many as the label layout is made for. The pane
 * has no room for all of them: about 32 are drawn.
 */
function PerfLabels({ bars }: { bars: readonly Bar[] }) {
  const { chart, candles } = useChart()
  const { levels, spots } = useMemo(() => {
    const last = bars.at(-1)!.close
    const levels = Array.from({ length: 40 }, (_, i): LevelLabel => ({
      id: `level-${i}`,
      kind: i % 4 === 0 ? 'own' : 'count',
      price: last * (0.95 + i * 0.0025),
      text: `Level number ${i + 1}`,
      short: `Level ${i + 1}`,
      tone: 'target',
      rank: 1 + (i % 16),
      line: 'dashed',
      keep: i % 8 === 0,
    }))
    const spots = Array.from({ length: 20 }, (_, i): SpotLabel => {
      const bar = bars[bars.length - 1 - i * 12]!
      return {
        id: `spot-${i}`,
        text: `Mark ${i + 1}`,
        tone: 'muted',
        rank: 10 + i,
        places: (w, h) => {
          const x = chart.timeScale().timeToCoordinate(bar.time) ?? NaN
          const y = candles.priceToCoordinate(bar.high) ?? NaN
          return [
            { x: x - w / 2, y: y - h - 6 },
            { x: x - w / 2, y: y + 6 },
          ]
        },
      }
    })
    return { levels, spots }
  }, [bars, chart, candles])
  useLevels('perf', levels)
  useSpots('perf', spots)
  return null
}

/** `?layer=` in the frame's address draws one overlay alone, so that its cost can be seen. */
type Layer =
  | 'none'
  | 'counts'
  | 'gaps'
  | 'pivots'
  | 'plan'
  | 'positions'
  | 'trend'
  | 'releases'
  | 'news'
  | 'moves'
  | 'labels'
  | 'all'

const layerOf = () => (new URLSearchParams(window.location.search).get('layer') ?? 'all') as Layer

function FiftyThousand({ overlays = true }: { overlays?: boolean }) {
  const layer = overlays ? layerOf() : 'none'
  // 60 made-up labels, to see the label layout alone; in 'all' the layers ask for their own.
  const labels = layer === 'labels'
  const has = (one: Layer) => layer === one || layer === 'all'
  const panes = useUi((s) => s.panes)
  const data = useMemo(() => {
    const bars = all()
    return { older: bars.slice(0, OLDER), history: bars.slice(OLDER) }
  }, [])
  const [store] = useState(createLiveTailStore)
  // The trend strip is drawn on daily and weekly charts only; here the daily spans are laid over
  // the 15m bars, a change of level every ten days, so that its drawing is measured too.
  const strip = useMemo(() => {
    const first = data.history[0]!.time
    const days = Math.ceil((data.history.at(-1)!.time - first) / 86_400)
    const levels = [0, 0.5, 1]
    return stripSpans(
      {
        instrument: 'BTCUSD@bitstamp-spot',
        through: new Date(data.history.at(-1)!.time * 1000).toISOString(),
        runs: Array.from({ length: Math.ceil(days / 10) }, (_, i) => ({
          known_from: new Date((first + i * 10 * 86_400) * 1000).toISOString(),
          score: levels[i % 3]!,
          size_limit: levels[i % 3]! / 2,
        })),
      },
      '1d',
    )
  }, [data])
  // Five counts with rank 1 highlighted: the overlays are on while the chart is measured, and
  // `withCounts` off is the same chart without them, for a same-run comparison.
  const scenarios = useMemo(
    () => fixtureScenarios({ bars: data.history, tf: '15m' }).slice(0, 5),
    [data],
  )
  const plan = useMemo(
    () => planFromBars(data.history, '15m', { analysis_instrument: instruments[0]!.key }),
    [data],
  )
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
        overlays={
          <>
            {has('positions') && <PositionLayer instrument={instruments[0]!} />}
            <Bench history={data.history} older={data.older} withCounts={overlays} />
            {labels && <PerfLabels bars={data.history} />}
            {has('counts') && (
              <ScenarioLayer shown={scenarios} highlighted={scenarios[0] ?? null} />
            )}
            <PerfMarketOverlays bars={data.history} gaps={has('gaps')} pivots={has('pivots')} />
            {has('trend') && <TrendStripOverlay spans={strip} />}
            {has('plan') && <PlanOverlay plan={plan} series="spot" revealKey={null} />}
            {has('releases') && <ReleaseLayer />}
            {has('news') && <NewsLayer />}
            {has('moves') && <MovesLayer instrument={instruments[0]!.key} />}
          </>
        }
      />
    </div>
  )
}

/** One open position around the last close, on the chart's market so that its lines are drawn. */
function seedPosition(client: QueryClient) {
  const close = all().at(-1)!.close
  seedAccount(client, {
    positions: [
      position({
        instrument: instruments[0]!.key,
        entry_price: close * 0.996,
        liq_price: close * 0.97,
        exits: [
          { kind: 'stop', price: close * 0.985, qty: null, source: 'position' },
          { kind: 'take_profit', price: close * 1.015, qty: 0.05, source: 'order' },
        ],
      }),
    ],
  })
}

/** 70 releases, 8 days apart, back from the last bar. */
function seedReleases(client: QueryClient) {
  const end = Date.parse(RELEASES_AS_OF)
  client.setQueryData(queryKeys.releases, {
    ...quietReleases,
    releases: Array.from({ length: 70 }, (_, i) => ({
      event: 'cpi' as const,
      ts: new Date(end - (69 - i) * 8 * 24 * 60 * 60_000).toISOString(),
    })),
  })
}

/** As many marks as the API gives, two hours apart, back from the last bar. */
function seedNews(client: QueryClient) {
  const end = all().at(-1)!.time
  seedNewsMarks(
    client,
    '15m',
    newsMarks({
      marks: Array.from({ length: 500 }, (_, i) =>
        mark(500 - i, new Date((end - i * 7200) * 1000).toISOString()),
      ),
      since: new Date((end - 500 * 7200) * 1000).toISOString(),
    }),
  )
}

/** As many moves as one request gives, six hours apart, back from the last bar. */
function seedMoves(client: QueryClient) {
  const end = all().at(-1)!.time
  seedChartMoves(
    client,
    Array.from({ length: 100 }, (_, i) =>
      move(100 - i, new Date((end - i * 6 * 3600) * 1000).toISOString()),
    ),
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
export const FiftyThousandBars = meta.story({
  beforeEach: () => {
    ;(globalThis as { __scenarioPerf?: boolean }).__scenarioPerf = true
    ;(globalThis as { __planPerf?: boolean }).__planPerf = true
    ;(globalThis as { __labelPerf?: boolean }).__labelPerf = true
  },
  render: () => (
    <Providers
      seed={(c) => {
        seedPosition(c)
        seedReleases(c)
        seedNews(c)
        seedMoves(c)
      }}
    >
      <FiftyThousand />
    </Providers>
  ),
})

/** The same without the wave counts, gap, FVG and pivot overlays: the baseline of the same run. */
export const FiftyThousandBarsNoOverlays = meta.story({
  render: () => (
    <Providers>
      <FiftyThousand overlays={false} />
    </Providers>
  ),
})
