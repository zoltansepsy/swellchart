/**
 * The chart's own reading (spec: Chart design): the candle under the pointer, or the newest one,
 * with every number named, and under it the pointer's price or the nearest levels. On the single
 * chart it lies at the top left with its place kept free; a chart of the grid has it in its head,
 * and a small one only its short form there.
 */
import { useEffect, useRef, useState, useSyncExternalStore } from 'react'
import { createPortal } from 'react-dom'
import { useStore } from 'zustand'

import { useChart, useRegistry } from '@/features/chart/overlays/hooks'
import { READOUT_SLOTS, type ReadoutLevel, type ReadoutSlot } from '@/features/chart/overlays/types'
import { distancePct, nearestLevel } from '@/features/chart/readout'
import { formatBarTime } from '@/features/chart/timeFormat'
import { label } from '@/features/help/terms'
import { formatPct, formatPrice, formatVolume } from '@/lib/format'
import { cn } from '@/lib/utils'
import { useUi } from '@/stores/ui'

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

/** A candle's figures as they are written. */
interface Figures {
  date: string
  open: string
  high: string
  low: string
  close: string
  /** null: the first loaded candle. */
  change: { arrow: string; size: string; tone: string } | null
  volume: string
  spike: boolean
  rsi: string | null
  macd: readonly [string, string, string] | '—' | null
}

const changeFigure = (change: number) => ({
  arrow: change > 0 ? '↑ ' : change < 0 ? '↓ ' : '',
  size: formatPct(Math.abs(change)).replace(/^\+/, ''),
  tone: change > 0 ? 'text-bull' : change < 0 ? 'text-bear' : '',
})

/** Of a small grid chart's figures: `head` stands above its candles, `rest` under the pointer. */
type FigurePart = 'all' | 'head' | 'rest'

function FigureLine({
  f,
  testid,
  part = 'all',
}: {
  f: Figures
  testid?: string
  part?: FigurePart
}) {
  const head = part !== 'rest'
  const rest = part !== 'head'

  const named = (name: string, value: string) => (
    <span className="whitespace-nowrap">
      <span className="text-muted-foreground">{name}</span> {value}
    </span>
  )
  return (
    <div className="price flex flex-wrap gap-x-3" data-testid={testid}>
      {head && <span className="whitespace-nowrap">{f.date}</span>}
      {rest && (
        <>
          {named(label('open'), f.open)}
          {named(label('high'), f.high)}
          {named(label('low'), f.low)}
        </>
      )}
      {head && named(label('close'), f.close)}
      {head && f.change && (
        <span className="whitespace-nowrap">
          <span className="text-muted-foreground">Change</span>{' '}
          <span className={f.change.tone}>
            {f.change.arrow}
            {f.change.size}
          </span>
        </span>
      )}
      {rest && <>{named(label('volume'), f.volume)}</>}
      {/* A warning: with the close, also where the other figures are only pointed at. */}
      {head && f.spike && <span className="text-warning">{label('price-spike')}</span>}
      {rest && (
        <>
          {f.rsi !== null && named('RSI', f.rsi)}
          {f.macd === '—' && named(label('macd'), '—')}
          {Array.isArray(f.macd) && (
            <>
              {named(label('macd'), f.macd[0]!)}
              {named('signal', f.macd[1]!)}
              {named('histogram', f.macd[2]!)}
            </>
          )}
        </>
      )}
    </div>
  )
}

/** The candle under the pointer, or the newest; null before there is one. */
function useFigures(unit: string | null): Figures | null {
  const { store, decimals, timeframe } = useChart()
  const shown = useStore(store, (s) => s.crosshair ?? s.latest)
  const panes = useUi((s) => s.panes)
  if (!shown) return null
  const { bar, prevClose, rsi, macd } = shown
  const p = (v: number) => formatPrice(v, decimals)
  return {
    date: formatBarTime(bar.time, timeframe),
    open: p(bar.open),
    high: p(bar.high),
    low: p(bar.low),
    close: p(bar.close),
    change: prevClose ? changeFigure(((bar.close - prevClose) / prevClose) * 100) : null,
    volume: unit ? `${formatVolume(bar.volume)} ${unit}` : formatVolume(bar.volume),
    spike: bar.spike,
    rsi: panes.rsi ? (rsi === null ? '—' : rsi.toFixed(2)) : null,
    macd: !panes.macd
      ? null
      : macd
        ? [
            macdText(macd.macd, decimals),
            macdText(macd.signal, decimals),
            macdText(macd.hist, decimals),
          ]
        : '—',
  }
}

/** The widest each figure of these candles can be written, to keep the room for it. */
function useWidest(): Figures {
  const { store, controller, decimals, timeframe } = useChart()
  // A newer candle or another one under the pointer may follow older pages that brought longer
  // numbers.
  useStore(store, (s) => `${s.latest?.bar.time}|${s.crosshair?.bar.time}`)
  const panes = useUi((s) => s.panes)
  const { high, spike } = controller.widest()
  const price = formatPrice(high, decimals)
  const signed = `−${macdText(high, decimals)}`
  return {
    // A long day and month.
    date: formatBarTime(Date.UTC(2028, 8, 28, 23, 45) / 1000, timeframe),
    open: price,
    high: price,
    low: price,
    close: price,
    change: changeFigure(-88.88),
    volume: formatVolume(888_880_000),
    spike,
    rsi: panes.rsi ? '88.88' : null,
    macd: panes.macd ? [signed, signed, signed] : null,
  }
}

/** While pointing: that price, from the price now and from the invalid level. */
function Pointer({ invalid }: { invalid: number | null }) {
  const { store, decimals } = useChart()
  const at = useStore(store, (s) => s.crosshairPrice)
  const close = useStore(store, (s) => s.latest?.bar.close ?? null)
  if (at === null || close === null) return null
  return (
    <p className="price">
      Pointer {formatPrice(at, decimals)}: {from(at, close, 'the price')}
      {invalid !== null && `, ${from(at, invalid, 'the invalid level')}`}
    </p>
  )
}

/**
 * The nearest gap (and, where nothing else says them, the count's levels), from the price. `short`
 * leaves "the price" unsaid; `most` keeps the first of them.
 */
function Levels({
  slots,
  testid,
  short = false,
  most = slots.length,
}: {
  slots: readonly ReadoutSlot[]
  testid?: string
  short?: boolean
  most?: number
}) {
  const { store, decimals } = useChart()
  const close = useStore(store, (s) => s.latest?.bar.close ?? null)
  const levels = useLevels(close)
    .filter((l) => slots.includes(l.slot))
    .slice(0, most)
  if (close === null || levels.length === 0) return null
  return (
    <p className="price flex flex-wrap gap-x-3" data-testid={testid}>
      {levels.map(({ slot, level }) => {
        if (level.text) return <span key={slot}>{level.text}</span>
        const name = level.label?.replace(/^Gap/, SLOT_NAME.gap) ?? SLOT_NAME[slot]
        return (
          <span key={slot} className={level.warn ? 'text-warning' : undefined}>
            <span className={level.warn ? undefined : SLOT_TONE[slot]}>
              {name} {formatPrice(level.price, decimals)}
            </span>
            ,{' '}
            {level.note ??
              (short
                ? from(level.price, close, 'the price').replace(/(above|below) the price$/, '$1')
                : from(level.price, close, 'the price'))}
          </span>
        )
      })}
    </p>
  )
}

function Second({ invalid, slots }: { invalid: number | null; slots: readonly ReadoutSlot[] }) {
  const { store } = useChart()
  const pointing = useStore(store, (s) => s.crosshairPrice !== null)
  return pointing ? <Pointer invalid={invalid} /> : <Levels slots={slots} testid="distances" />
}

/** Tells the chart which levels the head names: a quiet chart boxes no other on its axis. */
function useNamedLevels(most: number = READOUT_SLOTS.length) {
  const { store, controller } = useChart()
  const close = useStore(store, (s) => s.latest?.bar.close ?? null)
  const prices = useLevels(close)
    .slice(0, most)
    .map((l) => l.level.price)
    .join()
  useEffect(
    () => controller.labels.setNamed(prices ? prices.split(',').map(Number) : []),
    [controller, prices],
  )
}

/**
 * A grid cell's head: the candle and every level. Its height follows from the chart's width alone,
 * never from what is under the pointer: the longest the lines can be lies unseen under them.
 */
export function CellReading() {
  useNamedLevels()
  const figures = useFigures(null)
  const widest = useWidest()
  const { store } = useChart()
  const pointing = useStore(store, (s) => s.crosshairPrice !== null)
  return (
    <div className="text-xs">
      <div className="grid">
        <div aria-hidden className="invisible col-start-1 row-start-1">
          <FigureLine f={widest} />
        </div>
        <div className="col-start-1 row-start-1">
          {figures && <FigureLine f={figures} testid="readout" />}
        </div>
      </div>
      <div className="grid min-h-4">
        {/* The levels keep their lines while the pointer's one line stands in their place. */}
        <div
          aria-hidden={pointing || undefined}
          className={cn('col-start-1 row-start-1', pointing && 'invisible')}
        >
          <Levels slots={READOUT_SLOTS} testid="distances" />
        </div>
        <div className="col-start-1 row-start-1">
          <Pointer invalid={null} />
        </div>
      </div>
    </div>
  )
}

/** A grid chart narrower than this shows the box only while pointed at, and a shorter one. */
const NARROW = 450

/** The half of the price pane the box keeps to, away from the pointer; null: not pointed at. */
function usePointedSide(): 'top' | 'bottom' | null {
  const { controller } = useChart()
  const [side, setSide] = useState<'top' | 'bottom' | null>(null)
  useEffect(() => {
    const el = controller.chart.chartElement().closest<HTMLElement>('[data-chart-ready]')
    if (!el) return
    const move = (e: PointerEvent) => {
      const y = e.clientY - el.getBoundingClientRect().top
      setSide(y < controller.chart.paneSize(0).height / 2 ? 'bottom' : 'top')
    }
    const leave = () => setSide(null)
    // The keyboard's cursor points too; a chart that only kept the focus of a click does not.
    const key = () => setSide('top')
    el.addEventListener('pointermove', move)
    el.addEventListener('pointerleave', leave)
    el.addEventListener('keydown', key)
    el.addEventListener('blur', leave)
    return () => {
      el.removeEventListener('pointermove', move)
      el.removeEventListener('pointerleave', leave)
      el.removeEventListener('keydown', key)
      el.removeEventListener('blur', leave)
    }
  }, [controller])
  return side
}

/** A plot this wide, right of which the labels stand, holds the box's two full lines. */
const TWO_LINES = 200

/**
 * The box over a small grid chart: on the side away from the pointer, left of the labels' column
 * and above the "+N more labels" button. Its place is kept while it stands: the names and wave
 * numbers under it move out of its way or fold.
 *
 * A wide chart's box has the candle's other figures and the pointer's price. A narrow one's has two
 * short lines, the high and low and how far the pointer is, or with less room the high and the low
 * alone.
 */
function PointerBox({ f, side, narrow }: { f: Figures; side: 'top' | 'bottom'; narrow: boolean }) {
  const { store, controller } = useChart()
  const at = useStore(store, (s) => s.crosshairPrice)
  const close = useStore(store, (s) => s.latest?.bar.close ?? null)
  const box = useRef<HTMLDivElement>(null)
  const axis = controller.chart.priceScale('right').width()
  const plot = controller.chart.chartElement().clientWidth - axis - controller.labels.room - 8
  const pane = controller.chart.paneSize(0).height
  const twoWide = plot >= TWO_LINES

  useEffect(() => {
    const el = box.current
    if (!el) return
    const measure = () => {
      const { offsetLeft: x, offsetTop, offsetWidth: w, offsetHeight: h } = el
      // At the bottom the box hangs from its `top`.
      const y = side === 'top' ? offsetTop : Math.max(4, offsetTop - h)
      controller.labels.setReserved('pointer', [{ x, y, w, h }])
    }
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(el)
    return () => {
      observer.disconnect()
      controller.labels.setReserved('pointer', [])
    }
  }, [controller, side])

  return (
    <div
      ref={box}
      data-testid="cell-pointer"
      className="price pointer-events-none absolute left-1 z-20 rounded-md bg-chart-background px-1.5 py-0.5 text-xs"
      style={{
        maxWidth: narrow ? undefined : `max(15rem, ${plot}px)`,
        // In a pane lower than the box it stops 4 px under the top: it never covers the head.
        ...(side === 'top'
          ? { top: 4 }
          : { top: pane - 32, transform: `translateY(max(-100%, ${36 - pane}px))` }),
      }}
    >
      {narrow ? (
        <>
          <p className={cn('whitespace-nowrap', !twoWide && 'flex flex-col')}>
            <span>
              <span className="text-muted-foreground">{label('high')}</span> {f.high}
            </span>
            <span className={twoWide ? 'ml-2' : undefined}>
              <span className="text-muted-foreground">{label('low')}</span> {f.low}
            </span>
          </p>
          {twoWide && at !== null && close !== null && (
            <p className="whitespace-nowrap">Pointer {from(at, close, 'price')}</p>
          )}
        </>
      ) : (
        <>
          <FigureLine f={f} part="rest" />
          <Pointer invalid={null} />
        </>
      )}
    </div>
  )
}

/**
 * A small grid chart's head: date, close, change and two levels, so that the candles keep their
 * room. The other figures of the candle and the pointer's price lie over the chart while it is
 * pointed at, so the head's height never follows the pointer.
 */
export function CompactCellReading({ head }: { head: HTMLElement }) {
  useNamedLevels(2)
  const figures = useFigures(null)
  const widest = useWidest()
  const { store, controller } = useChart()
  const pointing = useStore(store, (s) => s.crosshair !== null)
  const side = usePointedSide()
  // Read with each move of the pointer, which is when the box is drawn.
  const narrow = pointing && controller.chart.chartElement().clientWidth < NARROW
  return (
    <>
      {createPortal(
        <div className="text-xs">
          <div className="grid">
            <div aria-hidden className="invisible col-start-1 row-start-1">
              <FigureLine f={widest} part="head" />
            </div>
            <div className="col-start-1 row-start-1">
              {figures && <FigureLine f={figures} testid="readout" part="head" />}
            </div>
          </div>
          <Levels slots={READOUT_SLOTS} testid="distances" short most={2} />
        </div>,
        head,
      )}
      {/* A narrow chart shows it only where the pointer is; a wide one also where it follows. */}
      {pointing && figures && (!narrow || side) && (
        <PointerBox f={figures} side={side ?? 'top'} narrow={narrow} />
      )}
    </>
  )
}

/**
 * Over the single chart, top left. Its place is kept: the price scale leaves it free, and no name
 * on the chart goes under it.
 */
export function Reading({ unit, invalid }: { unit: string; invalid: number | null }) {
  const { chart, controller } = useChart()
  const figures = useFigures(unit)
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

  // It never reaches under the price axis, which is as wide as its widest tag, nor over the labels
  // in the column beside it, the member's own position among them.
  const room = useSyncExternalStore(
    (notify) => controller.labels.onRoom(notify),
    () => controller.labels.room,
  )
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
      style={{
        maxWidth: `max(15rem, calc(100% - ${Math.max(axisWidth, 64) + room + 16}px))`,
      }}
    >
      {figures && <FigureLine f={figures} testid="readout" />}
      <div className="min-h-4">
        <Second invalid={invalid} slots={['gap']} />
      </div>
    </div>
  )
}
