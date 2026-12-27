import { useEffect, useRef, useState, type ComponentProps, type ReactNode } from 'react'
import { useStore } from 'zustand'

import { BottomSheet } from '@/components/BottomSheet'
import { LivePrice } from '@/components/LivePrice'
import { Button } from '@/components/ui/button'
import { Change, ChartLegend } from '@/features/chart/ChartLegend'
import { useChart } from '@/features/chart/overlays/hooks'
import { useBannerInset } from '@/features/chart/useBannerInset'
import { formatPrice } from '@/lib/format'
import { useUi } from '@/stores/ui'

type PhoneLegendProps = Omit<ComponentProps<typeof ChartLegend>, 'sheet'> & {
  symbol: string
  /** The count's name, warnings and position: grid rows under the price (see `NoteLines`). */
  notes?: (priceWarnings: string[], reading: boolean) => ReactNode
}

/** What is wrong with the prices, or that they are of another time. */
function priceWarnings({ stream, feedStale, delay, statusOverride }: PhoneLegendProps): string[] {
  if (statusOverride) return [statusOverride]
  return [
    ...(feedStale ? ['Stale: no new price'] : []),
    ...(delay ? [`Prices ${delay} late`] : []),
    ...(stream === 'reconnecting' ? ['Reconnecting…'] : []),
  ]
}

/**
 * A phone in portrait: two short lines over the chart, what must not be missed, and the whole
 * legend behind "Details".
 */
export function PhoneLegend(props: PhoneLegendProps) {
  const { symbol, notes, ...legend } = props
  const { controller, store, decimals, timeframe } = useChart()
  const latest = useStore(store, (s) => s.latest)
  const crosshair = useStore(store, (s) => s.crosshair)
  const inset = useBannerInset()
  const [open, setOpen] = useState(false)
  // A count, a marker or the market sheet opened from here takes this sheet's place.
  const covered = useUi((s) => s.detailSheetOpen || s.marketSheetOpen)
  if (covered && open) setOpen(false)

  // As in ChartLegend: the price scale keeps the candles under these lines.
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const el = box.current
    if (!el) return
    const measure = () => controller.setLegendBottom(el.offsetTop + el.offsetHeight)
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(el)
    return () => observer.disconnect()
  }, [controller, inset])

  const p = (v: number) => formatPrice(v, decimals)
  const change = latest?.prevClose
    ? ((latest.bar.close - latest.prevClose) / latest.prevClose) * 100
    : null

  return (
    <div
      ref={box}
      data-testid="phone-legend"
      // The right side stays free for the price axis.
      className="pointer-events-none absolute right-26 left-2 z-10"
      style={{ top: 8 + inset }}
    >
      <div className="grid grid-cols-[minmax(0,1fr)_auto] content-start items-center gap-x-2 rounded-md bg-chart-background/85 px-2 py-1 text-xs">
        {crosshair ? (
          // A finger on the chart: the candle under it, in the same two lines.
          <>
            <div className="price col-start-1">
              O {p(crosshair.bar.open)} · H {p(crosshair.bar.high)}
            </div>
            <div className="price col-start-1">
              L {p(crosshair.bar.low)} · C {p(crosshair.bar.close)}
            </div>
          </>
        ) : (
          <div className="col-start-1 flex flex-wrap items-baseline gap-x-2">
            <span className="font-medium">
              {symbol} · {timeframe}
            </span>
            {latest && (
              <LivePrice value={latest.bar.close} decimals={decimals} className="text-sm" />
            )}
            {latest && <Change pct={change} />}
          </div>
        )}
        {notes?.(priceWarnings(props), crosshair !== null)}
        <Button
          variant="outline"
          className="pointer-events-auto col-start-2 row-span-2 row-start-1 h-10"
          aria-haspopup="dialog"
          onClick={() => setOpen(true)}
        >
          Details
        </Button>
      </div>
      <BottomSheet open={open} onOpenChange={setOpen} title="Details" snapPoints={[0.6, 0.92]}>
        <ChartLegend {...legend} sheet />
      </BottomSheet>
    </div>
  )
}
