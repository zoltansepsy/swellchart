/** Row 2: the price with what it is of, and the count that is drawn. Read, not pressed, on the left. */
import { AlertTriangle } from 'lucide-react'
import { useStore } from 'zustand'

import { LivePrice } from '@/components/LivePrice'
import { Skeleton } from '@/components/ui/skeleton'
import type { PriceStatus } from '@/features/chart/bar/useStatus'
import { useChart } from '@/features/chart/overlays/hooks'
import { formatBarTime } from '@/features/chart/timeFormat'
import { changeWords, label } from '@/features/help/terms'
import { formatPct, formatPrice, formatVolume } from '@/lib/format'
import { cn } from '@/lib/utils'

export function PhoneFacts({
  status,
  older,
  countName,
  countPhrase,
  onCount,
}: {
  status: PriceStatus
  /** Older candles are loading or failed. */
  older: string | null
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
  const old = status.kind === 'stale' || status.kind === 'reconnecting'
  const pct = latest?.prevClose
    ? ((latest.bar.close - latest.prevClose) / latest.prevClose) * 100
    : null
  return (
    <div className="grid">
      {bar && (
        <div className="price col-start-1 row-start-1 flex flex-col justify-center px-3 text-xs">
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
          // Large text: the count goes under the price rather than a word to a line.
          'col-start-1 row-start-1 flex min-h-13 flex-wrap items-center gap-x-2 px-3 text-xs',
          bar && 'invisible',
        )}
      >
        <div className="shrink-0 leading-tight">
          <p className={cn('truncate text-muted-foreground', old && 'text-warning')}>
            {older ?? status.line}
          </p>
          {latest ? (
            <p className="flex items-baseline gap-2 whitespace-nowrap">
              <LivePrice
                flush
                value={latest.bar.close}
                decimals={decimals}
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
                    <>
                      <span className="price">
                        {`${pct > 0 ? '↑ ' : pct < 0 ? '↓ ' : ''}${formatPct(pct).replace(/^[+−]/, '')}`}
                      </span>{' '}
                      {changeWords(timeframe, status.kind === 'replay')}
                    </>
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
            className="min-h-10 min-w-[7rem] flex-1 text-right leading-tight focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none"
          >
            <span className="block text-muted-foreground">{countName}</span>
            <span className="block text-sm">{countPhrase}</span>
          </button>
        )}
      </div>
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
  const old = status.kind === 'stale' || status.kind === 'reconnecting'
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
    <div className="flex h-13 items-center px-3">
      <Skeleton className="h-8 w-40" />
    </div>
  )
}
