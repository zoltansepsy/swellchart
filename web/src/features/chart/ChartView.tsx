import { CandlestickChart, Loader2 } from 'lucide-react'
import { Fragment, type ReactNode } from 'react'

import { PHONE_LANDSCAPE_QUERY } from '@/app/layout'
import { EmptyState } from '@/components/EmptyState'
import { ErrorState } from '@/components/ErrorState'
import { ChartSkeleton } from '@/components/Skeletons'
import { Button } from '@/components/ui/button'
import { ChartLegend } from '@/features/chart/ChartLegend'
import { PhoneLegend } from '@/features/chart/PhoneLegend'
import type { PhoneNotesSlot } from '@/features/chart/PhoneNotes'
import { PriceChart } from '@/features/chart/PriceChart'
import { baseSymbol } from '@/features/gaps/chart/markets'
import type { CandlesState } from '@/features/chart/useCandles'
import { delayText, instrumentName, shortName } from '@/features/instruments/instruments'
import type { LiveTailStore } from '@/features/prices/liveTail'
import type { LiveStatus } from '@/features/prices/useLiveCandles'
import type { Timeframe } from '@/lib/contract'
import { useMediaQuery } from '@/hooks/useMediaQuery'
import { decimalsForTick } from '@/lib/format'
import type { Instrument } from '@/lib/market'
import { useUi, type ChartPane } from '@/stores/ui'
import { useWholeCount } from '@/features/scenarios/chart/wholeCount'

interface ChartViewProps {
  instrument: Instrument
  timeframe: Timeframe
  candles: CandlesState
  live: { store: LiveTailStore; status: LiveStatus }
  panes: Record<ChartPane, boolean>
  feedStale: boolean
  logScale?: boolean
  /** A side chart of the grid: no names at its levels. */
  quiet?: boolean
  /** Overlays (gaps, scenarios, plan levels): children of the chart, with `useChart`. */
  overlays?: ReactNode
  /**
   * Interactive rows at the end of the legend, one slot per owner (the scenario picker, #18's
   * toggles): additive, in the order given. Falsy nodes are skipped.
   */
  legendExtra?: readonly LegendSlot[]
  /** Replay: the legend and the screen-reader summary say which bars these are, not "live". */
  replay?: { label: string }
  /** A phone in portrait: what stays on the chart under the price, the warnings first of all. */
  phoneNotes?: PhoneNotesSlot
}

export interface LegendSlot {
  /** Who renders it: the React key, so owners never replace each other. */
  owner: string
  node: ReactNode
}

/** The screen body: the chart, its legend, and the loading, empty and error states. Props only. */
export function ChartView({
  instrument,
  timeframe,
  candles,
  live,
  panes,
  feedStale,
  logScale,
  quiet,
  overlays,
  legendExtra,
  replay,
  phoneNotes,
}: ChartViewProps) {
  const phone = useUi((s) => s.layoutMode === 'phone')
  const landscape = useMediaQuery(PHONE_LANDSCAPE_QUERY)
  // "Whole count" says itself that it is loading older prices.
  const wholeCountLoading = useWholeCount((s) => s.loading)
  const name = instrumentName(instrument)
  const slots = legendExtra?.filter((slot) => slot.node) ?? []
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

  const legend = {
    name,
    stream: live.status,
    feedStale,
    statusOverride: replay?.label,
    delay,
    children:
      slots.length > 0 && slots.map((slot) => <Fragment key={slot.owner}>{slot.node}</Fragment>),
  }

  return (
    <div className="relative size-full">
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
        {phone && !landscape ? (
          <PhoneLegend {...legend} symbol={shortName(instrument)} notes={phoneNotes} />
        ) : (
          <ChartLegend {...legend} />
        )}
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

      {candles.loadingOlder && !wholeCountLoading && (
        <div
          role="status"
          className="absolute bottom-10 left-14 z-10 inline-flex items-center gap-2 rounded-md bg-chart-background/85 px-2 py-1 text-xs text-muted-foreground"
        >
          <Loader2 className="size-3 animate-spin" aria-hidden />
          Loading older bars…
        </div>
      )}
      {candles.olderError !== null && !candles.loadingOlder && (
        <div
          role="status"
          className="absolute bottom-10 left-14 z-10 inline-flex items-center gap-2 rounded-md bg-chart-background/85 px-2 py-1 text-xs"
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
