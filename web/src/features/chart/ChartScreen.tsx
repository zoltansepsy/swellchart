import { Eye } from 'lucide-react'
import { lazy, Suspense, useEffect, useRef } from 'react'

import { EmptyState } from '@/components/EmptyState'
import { ErrorState } from '@/components/ErrorState'
import { ChartSkeleton } from '@/components/Skeletons'
import { PHONE_LANDSCAPE_QUERY } from '@/app/layout'
import { useAlertLink } from '@/app/useAlertLink'
import { PositionLayer } from '@/features/account/chart/PositionLayer'
import { ChartView } from '@/features/chart/ChartView'
import { DesktopLayout } from '@/features/chart/bar/DesktopLayout'
import { DesktopRows } from '@/features/chart/bar/DesktopRows'
import { olderState } from '@/features/chart/bar/older'
import { PhoneLayout } from '@/features/chart/bar/PhoneLayout'
import { PhoneRows } from '@/features/chart/bar/PhoneRows'
import type { DesktopSlots, PhoneSlots } from '@/features/chart/bar/rows'
import { ChartMarketOverlays } from '@/features/gaps/chart/ChartMarketOverlays'
import { useCandles } from '@/features/chart/useCandles'
import { ReleaseLayer } from '@/features/context/chart/ReleaseLayer'
import { useGapNotice } from '@/features/gaps/notice'
import { useInstruments } from '@/features/instruments/instruments'
import { NewsLayer } from '@/features/news/chart/NewsLayer'
import { MovesLayer } from '@/features/news/moves/chart/MovesLayer'
import { useMoveFocusEnds } from '@/features/news/moves/focus'
import { liveSourceFor } from '@/features/prices/sources'
import { replayActiveFor, useReplay } from '@/features/mtf/replay/replayStore'
import { useLiveCandles } from '@/features/prices/useLiveCandles'
import { PlanLayer } from '@/features/plans/chart/PlanLayer'
import { RoadMapLayer } from '@/features/roadmap/chart/RoadMapLayer'
import { ScenarioLayer } from '@/features/scenarios/chart/ScenarioLayer'
import { useChartScenarios } from '@/features/scenarios/chart/useChartScenarios'
import { WholeCountLayer } from '@/features/scenarios/chart/WholeCountLayer'
import { useWholeCount } from '@/features/scenarios/chart/wholeCount'
import { TrendStripLayer } from '@/features/trend/chart/TrendStripLayer'
import { useMediaQuery } from '@/hooks/useMediaQuery'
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
  const showMoves = useUi((s) => s.showMoves)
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

  useMoveFocusEnds(
    key,
    timeframe,
    special || !showMoves || candles.status === 'error',
    candles.olderError !== null ? candles.olderErrorAt : 0,
  )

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
  // "Whole count" says itself what it loads, in its own row.
  const { older, retry } = wholeCountLoading ? { older: null } : olderState(candles)
  const chart = (slots?: PhoneSlots & DesktopSlots) => {
    const rows = {
      instrument,
      scenarios,
      stream: live.status,
      loading: candles.status === 'pending',
      older,
      onRetryOlder: retry,
    }
    return !painted ? (
      <ChartSkeleton label="chart" />
    ) : (
      <ChartView
        instrument={instrument}
        timeframe={timeframe}
        candles={candles}
        live={live}
        panes={panes}
        logScale={logScale}
        overlays={
          <>
            {slots &&
              (phone ? (
                <PhoneRows {...rows} slots={slots} />
              ) : (
                <DesktopRows {...rows} slots={slots} />
              ))}
            {showReleases && <ReleaseLayer />}
            {showNews && <NewsLayer key={instrument.key} />}
            {showMoves && <MovesLayer key={instrument.key} instrument={instrument.key} />}
            {showRoadMap && <RoadMapLayer instrument={instrument} />}
            {showTrendFilter && <TrendStripLayer instrument={instrument} timeframe={timeframe} />}
            {showScenarios && scenarios.status === 'success' && (
              <ScenarioLayer
                shown={scenarios.shown}
                highlighted={scenarios.highlighted}
                total={scenarios.all.length}
                hidePassed
              />
            )}
            <WholeCountLayer
              counts={showScenarios ? scenarios : null}
              olderFailed={candles.olderError !== null && !candles.loadingOlder}
              hasOlder={candles.hasOlder}
              loadingOlder={candles.loadingOlder}
              row={slots?.view ?? null}
              onRetry={candles.retry}
            />
            <ChartMarketOverlays instrument={instrument} timeframe={timeframe} />
            <PositionLayer instrument={instrument} />
            <PlanLayer instrument={instrument} />
          </>
        }
      />
    )
  }
  if (phone) {
    return <PhoneLayout instrument={instrument.key} landscape={landscape} chart={chart} />
  }
  return <DesktopLayout chart={chart} />
}
