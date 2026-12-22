import { Eye } from 'lucide-react'

import { EmptyState } from '@/components/EmptyState'
import { ErrorState } from '@/components/ErrorState'
import { ChartSkeleton } from '@/components/Skeletons'
import { ChartView } from '@/features/chart/ChartView'
import { ChartMarketOverlays } from '@/features/gaps/chart/ChartMarketOverlays'
import { useCandles } from '@/features/chart/useCandles'
import { useInstruments } from '@/features/instruments/instruments'
import { liveSourceFor } from '@/features/prices/sources'
import { useLiveCandles } from '@/features/prices/useLiveCandles'
import { useUi } from '@/stores/ui'

/** The chart route: the shell's instrument and timeframe, the data hooks, and ChartView. */
export function ChartScreen() {
  const key = useUi((s) => s.instrument)
  const timeframe = useUi((s) => s.timeframe)
  const panes = useUi((s) => s.panes)
  const instruments = useInstruments()
  const instrument = instruments.data?.find((i) => i.key === key)
  const hasStream = instrument ? liveSourceFor(instrument) !== null : false

  const candles = useCandles(instrument?.key ?? null, timeframe, { live: hasStream })
  const live = useLiveCandles(instrument, timeframe, { onResume: candles.refreshRecent })

  if (instruments.isError && !instruments.data) {
    return (
      <ErrorState
        error={instruments.error}
        onRetry={() => void instruments.refetch()}
        retrying={instruments.isFetching}
      />
    )
  }
  if (instruments.data?.length === 0) {
    return (
      <EmptyState icon={Eye} title="No instruments are watched">
        Add an instrument to the watchlist to see its chart.
      </EmptyState>
    )
  }
  if (!instrument) return <ChartSkeleton label="chart" />

  return (
    <ChartView
      instrument={instrument}
      timeframe={timeframe}
      candles={candles}
      live={live}
      panes={panes}
      feedStale={instrument.feed_status === 'stale'}
      overlays={<ChartMarketOverlays instrument={instrument} timeframe={timeframe} />}
    />
  )
}
