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
import { ScenarioLayer } from '@/features/scenarios/chart/ScenarioLayer'
import { ScenarioPicker } from '@/features/scenarios/chart/ScenarioPicker'
import { useChartScenarios } from '@/features/scenarios/chart/useChartScenarios'
import { decimalsForTick } from '@/lib/format'
import { useUi } from '@/stores/ui'

/** The chart route: the shell's instrument and timeframe, the data hooks, and ChartView. */
export function ChartScreen() {
  const key = useUi((s) => s.instrument)
  const timeframe = useUi((s) => s.timeframe)
  const panes = useUi((s) => s.panes)
  const showScenarios = useUi((s) => s.showScenarios)
  const instruments = useInstruments()
  const instrument = instruments.data?.find((i) => i.key === key)
  const hasStream = instrument ? liveSourceFor(instrument) !== null : false

  const candles = useCandles(instrument?.key ?? null, timeframe, { live: hasStream })
  const live = useLiveCandles(instrument, timeframe, { onResume: candles.refreshRecent })
  // Before the early returns: hooks are never called conditionally.
  const scenarios = useChartScenarios(instrument?.key ?? null, timeframe, {
    enabled: showScenarios,
  })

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
      legendExtra={[
        {
          owner: 'scenarios',
          node: showScenarios ? (
            <ScenarioPicker state={scenarios} decimals={decimalsForTick(instrument.tick_size)} />
          ) : null,
        },
      ]}
      overlays={
        <>
          {showScenarios && scenarios.status === 'success' && (
            <ScenarioLayer
              shown={scenarios.shown}
              highlighted={scenarios.highlighted}
              total={scenarios.all.length}
            />
          )}
          <ChartMarketOverlays instrument={instrument} timeframe={timeframe} />
        </>
      }
    />
  )
}
