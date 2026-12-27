import {
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
} from 'react'
import { useStore } from 'zustand'
import type { StoreApi } from 'zustand/vanilla'

import { withLiveBars } from '@/features/chart/candles'
import { createChartStore, type ChartState } from '@/features/chart/chartStore'
import { readChartColors, useTokenVersion } from '@/features/chart/colors'
import { ChartController } from '@/features/chart/controller'
import { chartKeyAction } from '@/features/chart/keyboard'
import { ChartMarks } from '@/features/chart/overlays/ChartMarks'
import { ChartContext, type ChartContextValue } from '@/features/chart/overlays/context'
import { PriceLevel } from '@/features/chart/overlays/PriceLevel'
import { useRegistry } from '@/features/chart/overlays/hooks'
import { chartSummary } from '@/features/chart/summary'
import type { CandlesState } from '@/features/chart/useCandles'
import type { LiveTailStore } from '@/features/prices/liveTail'
import type { Timeframe } from '@/lib/contract'
import type { ChartPane } from '@/stores/ui'

export interface PriceChartProps {
  /** The instrument's display name, for the labels and the summary. */
  name: string
  decimals: number
  tickSize: number
  /** What the volume counts, named in its pane's title. */
  volumeUnit?: string
  timeframe: Timeframe
  candles: Pick<CandlesState, 'key' | 'history' | 'recent' | 'hasOlder' | 'loadOlder' | 'status'>
  live: LiveTailStore
  panes: Record<ChartPane, boolean>
  /** "Prices update live." / "Prices update every minute." */
  liveLabel: string
  /** A logarithmic price scale. */
  logScale?: boolean
  /** A side chart of the grid: boxes on the axis and wave numbers only, no names. */
  quiet?: boolean
  /** Overlays and the legend: rendered once the chart exists. */
  children?: ReactNode
}

/**
 * The chart: owns the controller's lifecycle, provides the overlay context, and is one focusable
 * group with keyboard access and a text summary. React never holds the bars; they are pushed to
 * the controller (see ChartController).
 */
export function PriceChart({
  name,
  decimals,
  tickSize,
  volumeUnit,
  timeframe,
  candles,
  live,
  panes,
  liveLabel,
  logScale = false,
  quiet = false,
  children,
}: PriceChartProps) {
  const host = useRef<HTMLDivElement>(null)
  const summaryId = useId()
  const [store] = useState(createChartStore)
  const [controller, setController] = useState<ChartController | null>(null)
  const [fontReady, setFontReady] = useState(false)
  const [announcement, setAnnouncement] = useState('')
  const tokenVersion = useTokenVersion()

  // The latest callbacks and first-render values, read once at mount.
  const loadOlder = useRef(candles.loadOlder)
  const initial = useRef({ decimals, tickSize, volumeUnit, timeframe })
  useEffect(() => {
    loadOlder.current = candles.loadOlder
  })

  useEffect(() => {
    const container = host.current
    if (!container) return
    const initialColors = readChartColors()
    const made = new ChartController({
      container,
      colors: initialColors,
      config: initial.current,
      store,
      onNearStart: () => loadOlder.current(),
      onAnnounce: setAnnouncement,
    })
    setController(made)
    let cancelled = false
    const fonts = typeof document !== 'undefined' ? document.fonts : undefined
    if (fonts?.load) {
      void fonts.load('12px "JetBrains Mono Variable"').then(
        () => {
          if (cancelled) return
          made.reapplyFont()
          setFontReady(true)
        },
        () => !cancelled && setFontReady(true),
      )
    } else setFontReady(true)
    return () => {
      cancelled = true
      // React cleans this component up before the overlays inside it, and they still detach from the
      // chart: removed now, it would be redrawn after that and throw "Object is disposed".
      queueMicrotask(() => made.destroy())
      setController(null)
    }
  }, [store])

  // Theme or palette changed on <html> (tokenVersion): read the tokens again.
  const colors = useMemo(
    () => (controller ? readChartColors() : null),
    // eslint-disable-next-line react-hooks/exhaustive-deps -- tokenVersion is the trigger
    [controller, tokenVersion],
  )
  useEffect(() => {
    if (colors) controller?.applyColors(colors)
  }, [controller, colors])

  useEffect(() => {
    controller?.configure({ decimals, tickSize, volumeUnit, timeframe })
  }, [controller, decimals, tickSize, volumeUnit, timeframe])
  useEffect(() => controller?.setHasOlder(candles.hasOlder), [controller, candles.hasOlder])
  useEffect(() => controller?.setPanes(panes), [controller, panes])
  useEffect(() => controller?.setLogScale(logScale), [controller, logScale])
  useEffect(() => controller?.labels.setQuiet(quiet), [controller, quiet])

  useEffect(() => {
    if (!controller) return
    const push = () =>
      controller.setData(
        candles.key,
        candles.history,
        withLiveBars(candles.recent, live.getSnapshot().bars),
      )
    push()
    return live.subscribe(push)
  }, [controller, candles.key, candles.history, candles.recent, live])

  // Ready: the colours, the font and the first data (or a state without data) are in.
  const settled = candles.status !== 'pending'
  useEffect(() => {
    markReady(store, controller !== null && fontReady && settled)
  }, [controller, fontReady, settled, store, candles.key])
  const ready = useStore(store, (s) => s.ready)

  const context = useMemo<ChartContextValue | null>(
    () =>
      controller && colors
        ? {
            controller,
            chart: controller.chart,
            candles: controller.candles,
            colors,
            decimals,
            timeframe,
            store,
            readoutSlots: controller.readoutSlots,
            summaryLines: controller.summaryLines,
            marks: controller.marks,
            timeToX: (time) => controller.timeToX(time),
          }
        : null,
    [controller, colors, decimals, timeframe, store],
  )

  const stats = useStore(store, (s) => s.stats)
  const extraLines = useRegistry(controller?.summaryLines ?? EMPTY_REGISTRY)
  const summary = chartSummary(stats, { name, tf: timeframe, decimals, liveLabel }, [
    ...extraLines.values(),
  ])

  const onKeyDown = (e: KeyboardEvent) => {
    // Keys typed in a control inside the chart (the scenario picker) are not the chart's.
    if (e.target !== e.currentTarget) return
    const action = chartKeyAction(e)
    if (!action || !controller) return
    e.preventDefault()
    controller.act(action)
  }

  return (
    <div
      role="group"
      aria-roledescription="chart"
      aria-label={`Price chart, ${name}, ${timeframe}`}
      aria-describedby={summaryId}
      aria-keyshortcuts="ArrowLeft ArrowRight Shift+ArrowLeft Shift+ArrowRight + - Home End Escape"
      tabIndex={0}
      data-chart-ready={ready ? 'true' : 'false'}
      className="relative size-full outline-none focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:ring-inset"
      onKeyDown={onKeyDown}
      onBlur={() => controller?.clearCursor()}
    >
      <div ref={host} className="size-full" />
      <p id={summaryId} className="sr-only">
        {summary}
      </p>
      <div aria-live="polite" className="sr-only">
        {announcement}
      </div>
      {context && (
        <ChartContext.Provider value={context}>
          {children}
          <PriceLevel />
          <ChartMarks />
        </ChartContext.Provider>
      )}
    </div>
  )
}

const NO_LINES: ReadonlyMap<string, string> = new Map()
const EMPTY_REGISTRY = {
  set() {},
  delete() {},
  getSnapshot: () => NO_LINES,
  subscribe: () => () => {},
}

function markReady(store: StoreApi<ChartState>, ready: boolean) {
  store.setState({ ready })
}
