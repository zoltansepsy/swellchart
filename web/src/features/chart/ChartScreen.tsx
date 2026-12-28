import { Eye } from 'lucide-react'
import { lazy, Suspense, useEffect, useRef } from 'react'

import { EmptyState } from '@/components/EmptyState'
import { ErrorState } from '@/components/ErrorState'
import { ChartSkeleton } from '@/components/Skeletons'
import { PHONE_LANDSCAPE_QUERY } from '@/app/layout'
import { useAlertLink } from '@/app/useAlertLink'
import { PositionChip } from '@/features/account/chart/PositionChip'
import { PositionLayer } from '@/features/account/chart/PositionLayer'
import { ChartView } from '@/features/chart/ChartView'
import { PhoneLayout } from '@/features/chart/bar/PhoneLayout'
import { PhoneRows } from '@/features/chart/bar/PhoneRows'
import type { PhoneSlots } from '@/features/chart/bar/rows'
import { ChartMarketOverlays } from '@/features/gaps/chart/ChartMarketOverlays'
import { useCandles } from '@/features/chart/useCandles'
import { ContextChip } from '@/features/context/chart/ContextChip'
import { ReleaseLayer } from '@/features/context/chart/ReleaseLayer'
import { useGapNotice } from '@/features/gaps/notice'
import { useInstruments } from '@/features/instruments/instruments'
import { NewsLayer } from '@/features/news/chart/NewsLayer'
import { liveSourceFor } from '@/features/prices/sources'
import { ChartModeButtons } from '@/features/mtf/ChartModeButtons'
import { ConflictChip } from '@/features/mtf/ConflictChip'
import { replayActiveFor, useReplay } from '@/features/mtf/replay/replayStore'
import { useLiveCandles } from '@/features/prices/useLiveCandles'
import { PlanLayer } from '@/features/plans/chart/PlanLayer'
import { RoadMapChip } from '@/features/roadmap/chart/RoadMapChip'
import { RoadMapLayer } from '@/features/roadmap/chart/RoadMapLayer'
import { ScenarioLayer } from '@/features/scenarios/chart/ScenarioLayer'
import { ScenarioPicker } from '@/features/scenarios/chart/ScenarioPicker'
import { useChartScenarios } from '@/features/scenarios/chart/useChartScenarios'
import { WholeCountLayer } from '@/features/scenarios/chart/WholeCountLayer'
import { useWholeCount } from '@/features/scenarios/chart/wholeCount'
import { TrendStripLayer } from '@/features/trend/chart/TrendStripLayer'
import { ChartTrendBadge } from '@/features/trend/TrendBadge'
import { useMediaQuery } from '@/hooks/useMediaQuery'
import { decimalsForTick } from '@/lib/format'
import { useUi } from '@/stores/ui'

// The grid and replay load when first used: they are not part of the chart's first paint.
const ChartModes = lazy(() => import('@/features/mtf/ChartModes'))

/**
 * False until the screen has painted once. Mounting the chart holds a slow phone for some hundred
 * milliseconds; with the instruments already answered it would do so before anything was shown.
 * A return to the chart has the app on screen already, so it mounts the chart at once.
 */
function usePainted(): boolean {
  const painted = useUi((s) => s.chartPainted)
  useEffect(() => {
    if (painted) return
    // A frame's callback runs before its paint; a task queued from it runs after.
    let timer: number | undefined
    const frame = requestAnimationFrame(() => {
      timer = window.setTimeout(() => useUi.setState({ chartPainted: true }))
    })
    return () => {
      cancelAnimationFrame(frame)
      window.clearTimeout(timer)
    }
  }, [painted])
  return painted
}

/** The chart route: the shell's instrument and timeframe, the data hooks, and ChartView. */
export function ChartScreen() {
  const key = useUi((s) => s.instrument)
  const timeframe = useUi((s) => s.timeframe)
  const panes = useUi((s) => s.panes)
  const showScenarios = useUi((s) => s.showScenarios)
  const userLogScale = useUi((s) => s.logScale)
  // A long count may turn the log scale on for its own view.
  const countLogScale = useWholeCount((s) => s.logScale)
  const logScale = userLogScale || countLogScale
  const showRoadMap = useUi((s) => s.showRoadMap)
  const showTrendFilter = useUi((s) => s.showTrendFilter)
  const showReleases = useUi((s) => s.showReleases)
  const showNews = useUi((s) => s.showNews)
  const wholeCountLoading = useWholeCount((s) => s.loading)
  const layoutMode = useUi((s) => s.layoutMode)
  const chartLayout = useUi((s) => s.chartLayout)
  const landscape = useMediaQuery(PHONE_LANDSCAPE_QUERY)
  const replayActive = useReplay(replayActiveFor(key))
  // The grid (desktop only) and replay take the chart over: this screen's own chart hooks then
  // get nothing to load, so there is no second stream and no extra requests.
  const grid = chartLayout === 'grid' && layoutMode === 'desktop'
  const special = grid || replayActive
  // `/chart?instrument=<key>` (alert links) shows that market.
  useAlertLink('instrument', (named, watched) => {
    if (watched.some((i) => i.key === named)) useUi.getState().setInstrument(named)
    else if (watched.length > 0) {
      useGapNotice.getState().set('The market of this link is not watched any more.')
    }
  })
  const painted = usePainted()
  const instruments = useInstruments()
  const instrument = instruments.data?.find((i) => i.key === key)
  const hasStream = instrument ? liveSourceFor(instrument) !== null : false

  const candles = useCandles(special ? null : (instrument?.key ?? null), timeframe, {
    live: hasStream,
  })
  const live = useLiveCandles(special ? undefined : instrument, timeframe, {
    onResume: candles.refreshRecent,
  })
  // Before the early returns: hooks are never called conditionally.
  const scenarios = useChartScenarios(instrument?.key ?? null, timeframe, {
    enabled: showScenarios && !special,
  })

  // Replay ends with the instrument it started on, and when this screen goes away.
  const lastKey = useRef(key)
  useEffect(() => {
    if (lastKey.current !== key) {
      lastKey.current = key
      useReplay.getState().exit()
    }
  }, [key])
  useEffect(() => () => useReplay.getState().exit(), [])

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
  if (special) {
    return (
      <Suspense fallback={<ChartSkeleton label="chart" />}>
        <ChartModes instrument={instrument} grid={grid} />
      </Suspense>
    )
  }

  const phone = layoutMode === 'phone'
  const chart = (slots?: PhoneSlots) =>
    !painted ? (
      <ChartSkeleton label="chart" />
    ) : (
      <ChartView
        bare={phone}
        instrument={instrument}
        timeframe={timeframe}
        candles={candles}
        live={live}
        panes={panes}
        logScale={logScale}
        feedStale={instrument.feed_status === 'stale'}
        legendExtra={[
          {
            owner: 'scenarios',
            node: showScenarios ? (
              <ScenarioPicker state={scenarios} decimals={decimalsForTick(instrument.tick_size)} />
            ) : null,
          },
          {
            owner: 'conflicts',
            node: showScenarios ? (
              <ConflictChip instrument={instrument.key} timeframe={timeframe} />
            ) : null,
          },
          { owner: 'positions', node: <PositionChip instrument={instrument} /> },
          {
            owner: 'roadmap',
            node: showRoadMap ? <RoadMapChip instrument={instrument} /> : null,
          },
          { owner: 'context', node: <ContextChip instrument={instrument} /> },
          { owner: 'trend', node: <ChartTrendBadge instrument={instrument} /> },
          { owner: 'modes', node: <ChartModeButtons instrument={instrument.key} /> },
        ]}
        overlays={
          <>
            {phone && slots && (
              <PhoneRows
                slots={slots}
                instrument={instrument}
                scenarios={scenarios}
                stream={live.status}
                loading={candles.status === 'pending'}
                // "Whole count" says itself what it loads, in its own row.
                older={
                  wholeCountLoading
                    ? null
                    : candles.loadingOlder
                      ? 'Loading older candles…'
                      : candles.olderError !== null
                        ? 'Older candles could not be loaded'
                        : null
                }
              />
            )}
            {showReleases && <ReleaseLayer />}
            {showNews && <NewsLayer key={instrument.key} />}
            {showRoadMap && <RoadMapLayer instrument={instrument} />}
            {showTrendFilter && <TrendStripLayer instrument={instrument} timeframe={timeframe} />}
            {showScenarios && scenarios.status === 'success' && (
              <ScenarioLayer
                shown={scenarios.shown}
                highlighted={scenarios.highlighted}
                total={scenarios.all.length}
                hidePassed={phone}
              />
            )}
            <WholeCountLayer
              counts={showScenarios ? scenarios : null}
              olderFailed={candles.olderError !== null && !candles.loadingOlder}
              hasOlder={candles.hasOlder}
              loadingOlder={candles.loadingOlder}
              row={phone ? (slots?.view ?? null) : undefined}
              onRetry={candles.retry}
            />
            <ChartMarketOverlays instrument={instrument} timeframe={timeframe} />
            <PositionLayer instrument={instrument} />
            <PlanLayer instrument={instrument} />
          </>
        }
      />
    )
  if (phone) {
    return <PhoneLayout instrument={instrument.key} landscape={landscape} chart={chart} />
  }
  return chart()
}
