import { CandlestickChart, Loader2 } from 'lucide-react'
import type { ReactNode } from 'react'

import { EmptyState } from '@/components/EmptyState'
import { ErrorState } from '@/components/ErrorState'
import { ChartSkeleton } from '@/components/Skeletons'
import { Button } from '@/components/ui/button'
import { ChartLegend } from '@/features/chart/ChartLegend'
import { PriceChart } from '@/features/chart/PriceChart'
import type { CandlesState } from '@/features/chart/useCandles'
import { instrumentName } from '@/features/instruments/instruments'
import type { LiveTailStore } from '@/features/prices/liveTail'
import type { LiveStatus } from '@/features/prices/useLiveCandles'
import type { Timeframe } from '@/lib/contract'
import { decimalsForTick } from '@/lib/format'
import type { Instrument } from '@/lib/market'
import type { ChartPane } from '@/stores/ui'

interface ChartViewProps {
  instrument: Instrument
  timeframe: Timeframe
  candles: CandlesState
  live: { store: LiveTailStore; status: LiveStatus }
  panes: Record<ChartPane, boolean>
  feedStale: boolean
  /** Overlays (gaps, scenarios, plan levels): children of the chart, with `useChart`. */
  overlays?: ReactNode
}

/** The screen body: the chart, its legend, and the loading, empty and error states. Props only. */
export function ChartView({
  instrument,
  timeframe,
  candles,
  live,
  panes,
  feedStale,
  overlays,
}: ChartViewProps) {
  const name = instrumentName(instrument)
  const decimals = decimalsForTick(instrument.tick_size)
  const hasNoData = candles.status === 'success' && candles.history.length === 0
  const liveLabel =
    live.status === 'unavailable' ? 'Prices update every minute.' : 'Prices update live.'

  return (
    <div className="relative size-full">
      <PriceChart
        name={name}
        decimals={decimals}
        tickSize={instrument.tick_size}
        timeframe={timeframe}
        candles={candles}
        live={live.store}
        panes={panes}
        liveLabel={liveLabel}
      >
        <ChartLegend name={instrument.symbol} stream={live.status} feedStale={feedStale} />
        {overlays}
      </PriceChart>

      {candles.status === 'pending' && (
        <div className="absolute inset-0 z-20 bg-background">
          <ChartSkeleton label="chart" />
        </div>
      )}
      {candles.status === 'error' && (
        <div className="absolute inset-0 z-20 bg-background">
          <ErrorState error={candles.error} onRetry={candles.retry} />
        </div>
      )}
      {hasNoData && (
        <div className="absolute inset-0 z-20 bg-background">
          <EmptyState icon={CandlestickChart} title="No candles yet">
            {name} has no {timeframe} bars stored yet. They appear once the data feed stores the
            first closed bar.
          </EmptyState>
        </div>
      )}

      {candles.loadingOlder && (
        <div
          role="status"
          className="absolute bottom-10 left-2 z-10 inline-flex items-center gap-2 rounded-md bg-chart-background/85 px-2 py-1 text-xs text-muted-foreground"
        >
          <Loader2 className="size-3 animate-spin" aria-hidden />
          Loading older bars…
        </div>
      )}
      {candles.olderError !== null && !candles.loadingOlder && (
        <div
          role="status"
          className="absolute bottom-10 left-2 z-10 inline-flex items-center gap-2 rounded-md bg-chart-background/85 px-2 py-1 text-xs"
        >
          Older bars could not be loaded
          <Button variant="outline" size="xs" onClick={candles.retry}>
            Try again
          </Button>
        </div>
      )}
    </div>
  )
}
