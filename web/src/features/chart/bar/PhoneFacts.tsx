/** Row 2: the price with what it is of, and the count that is drawn. Read, not pressed, on the left. */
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

  if (crosshair) {
    // A finger on the chart: both halves show that candle.
    const { bar } = crosshair
    const whole = (v: number) => formatPrice(v, v >= 10_000 ? 0 : decimals)
    return (
      <div className="price flex h-13 flex-col justify-center px-3 text-xs">
        <span className="text-muted-foreground">
          {formatBarTime(bar.time, timeframe)} · {label('volume')} {formatVolume(bar.volume)}
        </span>
        <span>
          O {whole(bar.open)} H {whole(bar.high)} L {whole(bar.low)} C {whole(bar.close)}
        </span>
      </div>
    )
  }

  const old = status.kind === 'stale' || status.kind === 'lost'
  const pct = latest?.prevClose
    ? ((latest.bar.close - latest.prevClose) / latest.prevClose) * 100
    : null
  return (
    <div className="flex h-13 items-center gap-2 px-3 text-xs">
      <div className="min-w-0 flex-1">
        <p className={cn('truncate text-muted-foreground', old && 'text-warning')}>
          {older ?? status.line}
        </p>
        {latest ? (
          <p className="flex items-baseline gap-2 whitespace-nowrap">
            <LivePrice
              value={latest.bar.close}
              decimals={decimals}
              className={cn('text-xl font-semibold', old && 'text-muted-foreground')}
            />
            <span
              className={cn(
                'price',
                !status.asOf && pct !== null && pct > 0 && 'text-bull',
                !status.asOf && pct !== null && pct < 0 && 'text-bear',
                status.asOf && 'text-muted-foreground',
              )}
            >
              {status.asOf ??
                (pct === null
                  ? ''
                  : `${pct > 0 ? '↑ ' : pct < 0 ? '↓ ' : ''}${formatPct(pct).replace(/^[+−]/, '')} ${changeWords(timeframe)}`)}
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
          className="min-h-10 max-w-[45%] text-right focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none"
        >
          <span className="block text-muted-foreground">{countName}</span>
          <span className="block text-sm">{countPhrase}</span>
        </button>
      )}
    </div>
  )
}

export function FactsSkeleton() {
  return (
    <div className="flex h-13 items-center px-3">
      <Skeleton className="h-8 w-40" />
    </div>
  )
}
