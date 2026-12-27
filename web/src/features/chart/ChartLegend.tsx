import { AlertTriangle, ArrowDown, ArrowUp, History } from 'lucide-react'
import { useEffect, useRef, useSyncExternalStore, type ReactNode } from 'react'
import { useStore } from 'zustand'

import { LivePrice } from '@/components/LivePrice'
import { useRegistry, useChart } from '@/features/chart/overlays/hooks'
import { READOUT_SLOTS, type ReadoutLevel, type ReadoutSlot } from '@/features/chart/overlays/types'
import {
  STATUS_TITLE,
  barReadout,
  distancePct,
  nearestLevel,
  streamStatusLabel,
} from '@/features/chart/readout'
import { useBannerInset } from '@/features/chart/useBannerInset'
import type { LiveStatus } from '@/features/prices/useLiveCandles'
import { formatPct, formatPrice, formatVolume } from '@/lib/format'
import { cn } from '@/lib/utils'
import { useUi, type ChartPane } from '@/stores/ui'

interface ChartLegendProps {
  /** "BTCUSDT · Binance spot". */
  name: string
  stream: LiveStatus
  feedStale: boolean
  /** Replay: shown in place of the stream status ("Replay: bars up to …"). */
  statusOverride?: string
  /** "about 8 h": the market's data arrives that late. Not shown with `statusOverride`. */
  delay?: string | null
  /** On a phone it stands in the Details sheet, not over the chart. */
  sheet?: boolean
  /** Extra rows under the readout (the scenario picker); interactive. */
  children?: ReactNode
}

const CHIPS: { pane: ChartPane; label: string }[] = [
  { pane: 'volume', label: 'Vol' },
  { pane: 'rsi', label: 'RSI' },
  { pane: 'macd', label: 'MACD' },
]

const SLOT_STYLE: Record<ReadoutSlot, { label: string; className: string }> = {
  invalidation: { label: 'Inv', className: 'text-invalidation' },
  target: { label: 'Target', className: 'text-target' },
  gap: { label: 'Gap', className: 'text-gap-cme' },
}

export function Change({ pct }: { pct: number | null }) {
  if (pct === null) return <span className="price text-muted-foreground">—</span>
  const up = pct > 0
  const down = pct < 0
  return (
    <span className={cn('price inline-flex items-center', up && 'text-bull', down && 'text-bear')}>
      {up && <ArrowUp className="size-3" aria-hidden />}
      {down && <ArrowDown className="size-3" aria-hidden />}
      {formatPct(pct)}
    </span>
  )
}

/** The chart's legend and readout (DOM over the price pane): identity, status, price, toggles, values. */
export function ChartLegend({
  name,
  stream,
  feedStale,
  statusOverride,
  delay,
  sheet = false,
  children,
}: ChartLegendProps) {
  const { chart, controller, store, decimals, timeframe, readoutSlots } = useChart()
  const latest = useStore(store, (s) => s.latest)
  const crosshair = useStore(store, (s) => s.crosshair)
  const crosshairPrice = useStore(store, (s) => s.crosshairPrice)
  const panes = useUi((s) => s.panes)
  const togglePane = useUi((s) => s.togglePane)
  const inset = useBannerInset()
  const providers = useRegistry(readoutSlots)

  // The price scale's top margin follows the legend's height, so the newest candles are never
  // under it (on a phone the legend is up to four lines tall).
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const el = box.current
    // In the sheet it takes no room from the chart.
    if (!el || sheet) return
    const measure = () => controller.setLegendBottom(el.offsetTop + el.offsetHeight)
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(el)
    return () => observer.disconnect()
  }, [controller, inset, sheet])

  // The legend never reaches under the price axis: its room is the chart minus the axis as wide
  // as it really is (axis tags such as "Inv 92,506.51" widen it), kept current on every render.
  const axisWidth = useSyncExternalStore(
    (notify) => {
      // The time scale resizes whenever the axis does (a tag widens it, the window changes).
      // The library fires this before it stores the new axis width: read it after the layout.
      const later = () => queueMicrotask(notify)
      chart.timeScale().subscribeSizeChange(later)
      return () => chart.timeScale().unsubscribeSizeChange(later)
    },
    () => chart.priceScale('right').width(),
  )

  const shown = crosshair ?? latest
  const p = (v: number) => formatPrice(v, decimals)
  const status = streamStatusLabel({ stream, feedStale })
  const latestChange = latest?.prevClose
    ? ((latest.bar.close - latest.prevClose) / latest.prevClose) * 100
    : null
  const shownReadout = shown
    ? barReadout(
        [
          ...(shown.prevClose !== null
            ? [{ ...shown.bar, close: shown.prevClose, time: (shown.bar.time - 1) as never }]
            : []),
          shown.bar,
        ],
        shown.prevClose !== null ? 1 : 0,
      )
    : null

  const ref = crosshairPrice ?? latest?.bar.close ?? null
  const levels: { slot: ReadoutSlot; level: ReadoutLevel; pct: number }[] = []
  if (ref !== null) {
    for (const slot of READOUT_SLOTS) {
      // Every provider of the slot offers a level; the readout shows the nearest to `ref`.
      const offered: ReadoutLevel[] = []
      for (const entry of providers.values()) {
        const level = entry.slot === slot ? entry.provider(ref) : null
        if (level) offered.push(level)
      }
      const level = nearestLevel(offered, ref)
      if (level) levels.push({ slot, level, pct: distancePct(level.price, ref) })
    }
  }

  return (
    <div
      ref={box}
      data-testid="chart-legend"
      className={sheet ? 'px-2 pb-4' : 'pointer-events-none absolute left-2 z-10'}
      style={
        sheet
          ? undefined
          : { top: 8 + inset, maxWidth: `calc(100% - ${Math.max(axisWidth, 64) + 16}px)` }
      }
    >
      <div className="inline-flex max-w-full flex-col gap-0.5 rounded-md bg-chart-background/85 px-2 py-1 text-xs">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <span className="font-medium">
            {name} · {timeframe}
          </span>
          {statusOverride ? (
            <span
              className="inline-flex items-center gap-1 text-muted-foreground"
              title={statusOverride}
            >
              <History className="size-3" aria-hidden />
              {statusOverride}
            </span>
          ) : (
            <span
              className={cn(
                'inline-flex items-center gap-1',
                feedStale ? 'text-warning' : 'text-muted-foreground',
              )}
              title={
                [
                  feedStale && 'The data feed is stale',
                  delay && `This market's data arrives ${delay} late`,
                ]
                  .filter(Boolean)
                  .join('. ') || STATUS_TITLE[stream]
              }
            >
              {feedStale && <AlertTriangle className="size-3" aria-hidden />}
              {delay ? `${status} · ${delay} late` : status}
            </span>
          )}
          {latest && <LivePrice value={latest.bar.close} decimals={decimals} className="text-sm" />}
          {latest && <Change pct={latestChange} />}
          <span className="pointer-events-auto inline-flex gap-1">
            {CHIPS.map(({ pane, label }) => (
              <button
                key={pane}
                type="button"
                aria-pressed={panes[pane]}
                onClick={() => togglePane(pane)}
                className={cn(
                  'h-6 rounded-md border px-2 text-xs transition-colors focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none',
                  panes[pane]
                    ? 'border-foreground/30 bg-accent text-accent-foreground'
                    : 'text-muted-foreground hover:bg-accent/50',
                )}
              >
                {label}
              </button>
            ))}
          </span>
        </div>

        {shown && shownReadout && (
          <div className="price flex flex-wrap gap-x-3" data-testid="readout">
            <span>O {p(shownReadout.open)}</span>
            <span>H {p(shownReadout.high)}</span>
            <span>L {p(shownReadout.low)}</span>
            <span>C {p(shownReadout.close)}</span>
            <Change pct={shownReadout.changePct} />
            <span>V {formatVolume(shownReadout.volume)}</span>
            {shownReadout.spike && <span className="text-warning">Spike</span>}
            {panes.rsi && <span>RSI {shown.rsi === null ? '—' : shown.rsi.toFixed(2)}</span>}
            {panes.macd && (
              <span>
                MACD{' '}
                {shown.macd
                  ? `${formatMacd(shown.macd.macd, decimals)} / ${formatMacd(shown.macd.signal, decimals)} / ${formatMacd(shown.macd.hist, decimals)}`
                  : '—'}
              </span>
            )}
          </div>
        )}

        {levels.length > 0 && (
          <div className="price flex flex-wrap gap-x-3" data-testid="distances">
            {levels.map(({ slot, level, pct }) => (
              <span key={slot} className={SLOT_STYLE[slot].className}>
                {level.label ?? SLOT_STYLE[slot].label} {p(level.price)} {formatPct(pct)}
              </span>
            ))}
          </div>
        )}

        {children && <div className="pointer-events-auto min-w-0">{children}</div>}
      </div>
    </div>
  )
}

function formatMacd(value: number, decimals: number): string {
  return value.toFixed(Math.max(2, decimals))
}
