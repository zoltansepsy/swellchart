import { CandlestickChart } from 'lucide-react'
import { useRef, type ReactNode } from 'react'

import { EmptyState } from '@/components/EmptyState'
import { ErrorState } from '@/components/ErrorState'
import { ChartSkeleton } from '@/components/Skeletons'
import { PriceChart } from '@/features/chart/PriceChart'
import { baseSymbol } from '@/features/gaps/chart/markets'
import type { CandlesState } from '@/features/chart/useCandles'
import { useCoveredRight } from '@/features/chart/useCoveredRight'
import { delayText, instrumentName } from '@/features/instruments/instruments'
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
  logScale?: boolean
  /** A side chart of the grid: no names at its levels. */
  quiet?: boolean
  /** Overlays (gaps, scenarios, plan levels): children of the chart, with `useChart`. */
  overlays?: ReactNode
  /** Replay: the screen-reader summary say which bars these are, not "live". */
  replay?: { label: string }
}

/** The chart with its loading, empty and error states; the rows around it say the rest. Props only. */
export function ChartView({
  instrument,
  timeframe,
  candles,
  live,
  panes,
  logScale,
  quiet,
  overlays,
  replay,
}: ChartViewProps) {
  const name = instrumentName(instrument)
  const decimals = decimalsForTick(instrument.tick_size)
  const hasNoData = candles.status === 'success' && candles.history.length === 0
  const delay = delayText(instrument)
  const liveLabel = replay
    ? replay.label
    : delay
      ? `Prices arrive ${delay} late.`
      : live.status === 'unavailable'
        ? 'Prices update every minute.'
        : 'Prices update live.'

  const frame = useRef<HTMLDivElement>(null)
  const covered = useCoveredRight(frame)
  return (
    <div ref={frame} className="relative size-full">
      {/* Beside an open panel the chart is drawn narrower, price axis and names included. */}
      <div className="absolute inset-y-0 left-0" style={{ right: covered }}>
        <PriceChart
          name={name}
          decimals={decimals}
          tickSize={instrument.tick_size}
          volumeUnit={instrument.venue === 'cme' ? 'contracts' : baseSymbol(instrument.symbol)}
          timeframe={timeframe}
          candles={candles}
          live={live.store}
          panes={panes}
          liveLabel={liveLabel}
          logScale={logScale}
          quiet={quiet}
        >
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
      </div>
    </div>
  )
}
