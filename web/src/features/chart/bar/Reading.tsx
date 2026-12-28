/**
 * The chart's own reading (spec: Chart design): the candle under the pointer, or the newest one,
 * with every number named, and under it the pointer's price or the nearest levels. On the single
 * chart it lies at the top left with its place kept free; a chart of the grid has it in its head.
 */
import { ArrowDown, ArrowUp } from 'lucide-react'
import { useEffect, useRef, useSyncExternalStore } from 'react'
import { useStore } from 'zustand'

import { useChart, useRegistry } from '@/features/chart/overlays/hooks'
import { READOUT_SLOTS, type ReadoutLevel, type ReadoutSlot } from '@/features/chart/overlays/types'
import { distancePct, nearestLevel } from '@/features/chart/readout'
import { formatBarTime } from '@/features/chart/timeFormat'
import { label } from '@/features/help/terms'
import { formatPct, formatPrice, formatVolume } from '@/lib/format'
import { cn } from '@/lib/utils'
import { useUi } from '@/stores/ui'

/** "Invalid below", "Invalid above": the side the level stands on, seen from the price. */
export interface NamedLevel {
  name: string
  price: number
}

const SLOT_NAME: Record<ReadoutSlot, string> = {
  invalidation: 'Invalid',
  target: 'Target',
  gap: 'Nearest gap',
}
const SLOT_TONE: Record<ReadoutSlot, string> = {
  invalidation: 'text-invalidation',
  target: 'text-target',
  gap: 'text-gap-cme',
}

/** "1.5% below the price". */
function from(value: number, ref: number, of: string): string {
  const pct = distancePct(value, ref)
  const size = formatPct(Math.abs(pct)).replace(/^[+−]/, '')
  return Number(size.slice(0, -1)) === 0
    ? `at ${of}`
    : `${size} ${pct > 0 ? 'above' : 'below'} ${of}`
}

/** The levels the layers offer, the nearest to `ref` in each slot. */
function useLevels(ref: number | null) {
  const { readoutSlots } = useChart()
  const providers = useRegistry(readoutSlots)
  const levels: { slot: ReadoutSlot; level: ReadoutLevel }[] = []
  if (ref === null) return levels
  for (const slot of READOUT_SLOTS) {
    const offered: ReadoutLevel[] = []
    for (const entry of providers.values()) {
      const level = entry.slot === slot ? entry.provider(ref) : null
      if (level) offered.push(level)
    }
    const level = nearestLevel(offered, ref)
    if (level) levels.push({ slot, level })
  }
  return levels
}

const macdText = (value: number, decimals: number) => value.toFixed(Math.max(2, decimals))

/** The candle's own figures. */
function Candle({ unit }: { unit: string }) {
  const { store, decimals, timeframe } = useChart()
  const shown = useStore(store, (s) => s.crosshair ?? s.latest)
  const panes = useUi((s) => s.panes)
  if (!shown) return null
  const { bar, prevClose, rsi, macd } = shown
  const change = prevClose ? ((bar.close - prevClose) / prevClose) * 100 : null
  const named = (name: string, value: string) => (
    <span className="whitespace-nowrap">
      <span className="text-muted-foreground">{name}</span> {value}
    </span>
  )
  const p = (v: number) => formatPrice(v, decimals)
  return (
    <div className="price flex flex-wrap gap-x-3" data-testid="readout">
      <span className="whitespace-nowrap">{formatBarTime(bar.time, timeframe)}</span>
      {named(label('open'), p(bar.open))}
      {named(label('high'), p(bar.high))}
      {named(label('low'), p(bar.low))}
      {named(label('close'), p(bar.close))}
      {change !== null && (
        <span
          className={cn(
            'inline-flex items-center whitespace-nowrap',
            change > 0 && 'text-bull',
            change < 0 && 'text-bear',
          )}
        >
          {change > 0 && <ArrowUp className="size-3" aria-hidden />}
          {change < 0 && <ArrowDown className="size-3" aria-hidden />}
          <span className="mr-1 text-muted-foreground">Change</span>
          {formatPct(change)}
        </span>
      )}
      {named(label('volume'), `${formatVolume(bar.volume)} ${unit}`)}
      {bar.spike && <span className="text-warning">{label('price-spike')}</span>}
      {panes.rsi && named('RSI', rsi === null ? '—' : rsi.toFixed(2))}
      {panes.macd &&
        (macd ? (
          <>
            {named(label('macd'), macdText(macd.macd, decimals))}
            {named('signal', macdText(macd.signal, decimals))}
            {named('histogram', macdText(macd.hist, decimals))}
          </>
        ) : (
          named(label('macd'), '—')
        ))}
    </div>
  )
}

/** While pointing: that price, from the price now and from the invalid level. */
function Pointer({ invalid }: { invalid: NamedLevel | null }) {
  const { store, decimals } = useChart()
  const at = useStore(store, (s) => s.crosshairPrice)
  const close = useStore(store, (s) => s.latest?.bar.close ?? null)
  if (at === null || close === null) return null
  return (
    <p className="price">
      Pointer {formatPrice(at, decimals)}: {from(at, close, 'the price')}
      {invalid && `, ${from(at, invalid.price, invalid.name)}`}
    </p>
  )
}

/** The nearest gap (and, where nothing else says them, the count's levels), from the price. */
function Levels({ slots }: { slots: readonly ReadoutSlot[] }) {
  const { store, decimals } = useChart()
  const close = useStore(store, (s) => s.latest?.bar.close ?? null)
  const levels = useLevels(close).filter((l) => slots.includes(l.slot))
  if (close === null || levels.length === 0) return null
  return (
    <p className="price flex flex-wrap gap-x-3" data-testid="distances">
      {levels.map(({ slot, level }) => {
        const name = level.label?.replace(/^Gap/, SLOT_NAME.gap) ?? SLOT_NAME[slot]
        return (
          <span key={slot}>
            <span className={SLOT_TONE[slot]}>
              {name} {formatPrice(level.price, decimals)}
            </span>
            , {from(level.price, close, 'the price')}
          </span>
        )
      })}
    </p>
  )
}

function Second({ invalid, slots }: { invalid: NamedLevel | null; slots: readonly ReadoutSlot[] }) {
  const { store } = useChart()
  const pointing = useStore(store, (s) => s.crosshairPrice !== null)
  return pointing ? <Pointer invalid={invalid} /> : <Levels slots={slots} />
}

/** A grid cell's head: the candle and every level. */
export function CellReading({ unit }: { unit: string }) {
  return (
    <div className="text-xs">
      <Candle unit={unit} />
      <div className="min-h-4">
        <Second invalid={null} slots={READOUT_SLOTS} />
      </div>
    </div>
  )
}

/**
 * Over the single chart, top left. Its place is kept: the price scale leaves it free, and no name
 * on the chart goes under it.
 */
export function Reading({ unit, invalid }: { unit: string; invalid: NamedLevel | null }) {
  const { chart, controller } = useChart()
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const el = box.current
    if (!el) return
    const measure = () => {
      const { offsetLeft: x, offsetTop: y, offsetWidth: w, offsetHeight: h } = el
      controller.setLegendBottom(y + h)
      controller.labels.setReserved('reading', [{ x, y, w, h }])
    }
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(el)
    return () => {
      observer.disconnect()
      controller.labels.setReserved('reading', [])
    }
  }, [controller])

  // It never reaches under the price axis, which is as wide as its widest tag.
  const axisWidth = useSyncExternalStore(
    (notify) => {
      // The library fires this before it stores the new axis width: read it after the layout.
      const later = () => queueMicrotask(notify)
      chart.timeScale().subscribeSizeChange(later)
      return () => chart.timeScale().unsubscribeSizeChange(later)
    },
    () => chart.priceScale('right').width(),
  )

  return (
    <div
      ref={box}
      data-testid="chart-reading"
      className="pointer-events-none absolute top-1 left-2 z-10 rounded-md bg-chart-background/85 px-2 py-0.5 text-xs"
      style={{ maxWidth: `calc(100% - ${Math.max(axisWidth, 64) + 16}px)` }}
    >
      <Candle unit={unit} />
      <div className="min-h-4">
        <Second invalid={invalid} slots={['gap']} />
      </div>
    </div>
  )
}
