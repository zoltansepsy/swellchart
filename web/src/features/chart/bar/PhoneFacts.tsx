/** Row 2: the price with what it is of, and the count that is drawn. Read, not pressed, on the left. */
import { AlertTriangle } from 'lucide-react'
import { useStore } from 'zustand'

import { LivePrice } from '@/components/LivePrice'
import { Skeleton } from '@/components/ui/skeleton'
import { PriceChange } from '@/features/chart/bar/PriceChange'
import type { PriceStatus } from '@/features/chart/bar/useStatus'
import { useChart } from '@/features/chart/overlays/hooks'
import { formatBarTime } from '@/features/chart/timeFormat'
import { label } from '@/features/help/terms'
import { formatPrice, formatVolume } from '@/lib/format'
import { cn } from '@/lib/utils'

export function PhoneFacts({
  status,
  older,
  onRetryOlder,
  countName,
  countPhrase,
  onCount,
}: {
  status: PriceStatus
  /** Older candles are loading or failed. */
  older: string | null
  /** The failed older page can be asked for again. */
  onRetryOlder?: () => void
  countName: string
  countPhrase: string
  onCount: () => void
}) {
  const { store, decimals, timeframe } = useChart()
  const latest = useStore(store, (s) => s.latest)
  const crosshair = useStore(store, (s) => s.crosshair)

  // A finger on the chart: the row shows that candle. The price and the count stay laid out under
  // it, so that the row, and with it the chart, keeps its height.
  const bar = crosshair?.bar
  const whole = (v: number) => formatPrice(v, v >= 10_000 ? 0 : decimals)
  const old = status.old
  const pct = latest?.prevClose
    ? ((latest.bar.close - latest.prevClose) / latest.prevClose) * 100
    : null
  return (
    <FactsFrame>
      {bar && (
        <div className="price col-start-1 row-start-1 flex flex-col justify-center overflow-hidden px-3 text-xs">
          <span className="text-muted-foreground">
            {formatBarTime(bar.time, timeframe)} · {label('volume')} {formatVolume(bar.volume)}
          </span>
          <span>
            O {whole(bar.open)} H {whole(bar.high)} L {whole(bar.low)} C {whole(bar.close)}
          </span>
        </div>
      )}
      <div
        className={cn(
          'col-start-1 row-start-1 flex min-h-0 flex-col justify-center overflow-hidden px-3 text-xs',
          '@min-[22.5rem]:flex-row @min-[22.5rem]:items-center @min-[22.5rem]:justify-start @min-[22.5rem]:gap-x-2',
          bar && 'invisible',
        )}
      >
        <div className="shrink-0 leading-tight">
          <p
            className={cn(
              'truncate text-muted-foreground',
              older && onRetryOlder && 'overflow-visible whitespace-normal',
              old && 'text-warning',
            )}
          >
            {older ?? status.line}
            {older && onRetryOlder && (
              // Short on the row, with a finger's height around it.
              <button
                type="button"
                onClick={onRetryOlder}
                className="relative ml-2 text-foreground underline after:absolute after:-inset-x-2 after:-inset-y-3 focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none"
              >
                Try again
              </button>
            )}
          </p>
          {latest ? (
            <p className="flex items-baseline gap-2 whitespace-nowrap">
              <LivePrice
                flush
                value={latest.bar.close}
                // Whole numbers above 10,000, as on the chart's scale: the count beside it needs
                // the room.
                decimals={latest.bar.close >= 10_000 ? 0 : decimals}
                className={cn(
                  'text-lg font-semibold max-[379px]:text-base',
                  old && 'text-muted-foreground',
                )}
              />
              <span
                className={cn(
                  !status.asOf && pct !== null && pct > 0 && 'text-bull',
                  !status.asOf && pct !== null && pct < 0 && 'text-bear',
                  status.asOf && 'text-muted-foreground',
                )}
              >
                {/* The words in the text font: the count's name beside them needs the room. */}
                {status.asOf ??
                  (pct !== null && (
                    <PriceChange
                      pct={pct}
                      timeframe={timeframe}
                      replay={status.kind === 'replay'}
                    />
                  ))}
              </span>
            </p>
          ) : (
            <p className="text-muted-foreground">no price</p>
          )}
        </div>
        {countName && (
          <button
            type="button"
            onClick={onCount}
            className="min-h-10 min-w-0 shrink-0 text-right @min-[22.5rem]:flex-1 @min-[22.5rem]:shrink leading-tight focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none"
          >
            <span className="block whitespace-nowrap text-muted-foreground">{countName}</span>
            <span className="block text-sm leading-tight">{countPhrase}</span>
          </button>
        )}
      </div>
    </FactsFrame>
  )
}

/**
 * The price row's room. One line (the price beside the count) or two (the count under the price) by
 * the screen's width in text sizes alone, and the height is kept whatever stands in it.
 */
function FactsFrame({ children }: { children: React.ReactNode }) {
  return (
    <div className="@container">
      <div className="grid h-21 grid-rows-[100%] @min-[22.5rem]:h-13">{children}</div>
    </div>
  )
}

/** A turned phone's one line: what the price is of, the price, and the first warning. */
export function PhoneLine({
  status,
  warnings,
  onOpen,
}: {
  status: PriceStatus
  warnings: readonly string[]
  onOpen: () => void
}) {
  const { store, decimals } = useChart()
  const latest = useStore(store, (s) => s.latest)
  const bar = useStore(store, (s) => s.crosshair?.bar)
  const price = (v: number) => formatPrice(v, decimals)
  const old = status.old
  const more = warnings.length - 1
  return (
    <button
      type="button"
      data-testid="phone-line"
      onClick={onOpen}
      className={cn(
        'flex h-8 w-full items-center gap-2 px-3 text-left text-xs whitespace-nowrap focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none focus-visible:ring-inset',
        old && 'bg-warning/12',
      )}
    >
      {bar ? (
        // Under a finger: that candle.
        <span className="price">
          O {price(bar.open)} H {price(bar.high)} L {price(bar.low)} C {price(bar.close)}
        </span>
      ) : (
        <>
          <span className="text-muted-foreground">{status.line}</span>
          {latest && <span className="price">{price(latest.bar.close)}</span>}
          {status.asOf && <span className="text-muted-foreground">{status.asOf}</span>}
        </>
      )}
      {!bar && warnings[0] && (
        <span className="flex min-w-0 items-center gap-1">
          <AlertTriangle aria-hidden className="size-3.5 shrink-0 text-warning" />
          <span className="truncate">{warnings[0]}</span>
          {more > 0 && <span>· {more === 1 ? '1 more warning' : `${more} more warnings`}</span>}
        </span>
      )}
    </button>
  )
}

export function FactsSkeleton() {
  return (
    <FactsFrame>
      <div className="flex items-center px-3">
        <Skeleton className="h-8 w-40" />
      </div>
    </FactsFrame>
  )
}
