import { Loader2 } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'

import { Button } from '@/components/ui/button'
import { SPAN_MIN_BAR_SPACING } from '@/features/chart/controller'
import { useChart } from '@/features/chart/overlays/hooks'
import { onUserMove } from '@/features/chart/overlays/userMove'
import type { ChartScenarios } from '@/features/scenarios/chart/useChartScenarios'
import {
  countSpan,
  countStart,
  needsLogScale,
  useWholeCount,
} from '@/features/scenarios/chart/wholeCount'
import type { Scenario } from '@/lib/contract'
import { cn } from '@/lib/utils'
import { useUi } from '@/stores/ui'

interface Phase {
  id: number
  name: 'loading' | 'shown'
  cut: boolean
}

/** What the chart draws of the wave counts; null while they are switched off. */
type Counts = Pick<ChartScenarios, 'status' | 'all' | 'highlighted'> | null

/** What the line says about the view, and the count it offers to show instead. */
function describe(
  counts: Counts,
  asked: Scenario,
  inView: boolean,
  cut: boolean,
): { text: string; whole: boolean; offer: Scenario | null } {
  const not = (text: string, offer: Scenario | null = null) => ({ text, offer, whole: false })
  if (!counts) return not('Wave counts are switched off')
  if (counts.status === 'error') return not('Wave counts could not be loaded')
  if (counts.status === 'pending') return not('')
  const drawn = counts.highlighted
  if (drawn?.scenario_id !== asked.scenario_id) {
    const stored = counts.all.some((s) => s.scenario_id === asked.scenario_id)
    return not(stored ? 'Another count is picked' : 'That count is gone', drawn)
  }
  if (!inView) return not('Not all of the count is in view', drawn)
  const text = cut ? 'The count starts before what fits here' : 'The whole count'
  return { text, whole: !cut, offer: null }
}

/**
 * Carries out "show the whole count" on this chart: loads older pages until the count's first
 * point is in, zooms out to it, says so in one line and offers the way back. A child of the chart.
 * `olderFailed`: older bars could not be loaded; the chart's own line says so, except on a phone.
 * `row`: a phone's row beside the chart, in place of a line over it (null until it is there).
 */
export function WholeCountLayer({
  counts,
  olderFailed,
  hasOlder,
  loadingOlder,
  row,
  onRetry,
}: {
  counts: Counts
  olderFailed: boolean
  hasOlder: boolean
  loadingOlder: boolean
  row?: HTMLElement | null
  onRetry?: () => void
}) {
  const inRow = row !== undefined
  const { chart, controller, store, timeframe } = useChart()
  const request = useWholeCount((s) => s.request)
  const logScale = useWholeCount((s) => s.logScale)
  const instrument = useUi((s) => s.instrument)
  const phone = useUi((s) => s.layoutMode === 'phone')
  /** Whether the shown count's first point and newest bar are still on screen. */
  const [inView, setInView] = useState(true)
  const span = useRef<{ first: number; last: number } | null>(null)
  const failed = useRef(olderFailed)
  useEffect(() => {
    failed.current = olderFailed
  }, [olderFailed])
  /** Older pages were asked for: leaving the chart now ends the request. */
  const started = useRef(false)
  const [phase, setPhase] = useState<Phase | null>(null)
  /** The zoom before the first whole view, to come back to. */
  const former = useRef<number | null>(null)
  /** Tries again while the request still waits for older bars. */
  const retry = useRef<(() => void) | null>(null)

  useEffect(() => {
    if (!request) {
      former.current = null
      return
    }
    const { scenario, id } = request
    const { clear } = useWholeCount.getState()
    // Another market or timeframe was chosen since: the view it asked for is gone.
    if (scenario.instrument !== instrument || scenario.timeframe !== timeframe) {
      clear()
      return
    }
    const start = countStart(scenario)
    if (start === null) {
      clear()
      return
    }
    const dataKey = `${scenario.instrument}|${scenario.timeframe}`
    let shown = false
    let moved = false
    let frame = 0
    const attempt = () => {
      const state = store.getState()
      if (moved || !state.ready || state.dataKey !== dataKey || !state.latest) return
      const bars = controller.loadedBars
      // Once the loaded bars alone overfill the screen, older pages cannot make the count fit.
      const fits = bars.length < controller.plotWidth / SPAN_MIN_BAR_SPACING
      if (start < bars[0]!.time && controller.canLoadOlder && fits) {
        started.current = true
        setPhase({ id, name: 'loading', cut: false })
        useWholeCount.setState({ loading: true })
        // A failed page is asked for again by "Try again" alone.
        if (!failed.current) controller.loadOlderBars()
        return
      }
      const first = controller.timeToLogical(start)!
      const view = countSpan(
        first,
        bars.length - 1,
        controller.plotWidth,
        SPAN_MIN_BAR_SPACING,
        controller.labels.room,
      )
      former.current ??= controller.barSpacing
      if (!shown && !useUi.getState().logScale && needsLogScale(scenario, bars)) {
        useWholeCount.setState({ logScale: true })
      }
      controller.showSpan(view.from, view.to)
      shown = true
      // Older than anything the app can load is also "not all of it".
      const cut = view.cut || start < bars[0]!.time
      span.current = { first: cut ? view.from : first, last: bars.length - 1 }
      setInView(true)
      useWholeCount.setState({ done: true, loading: false })
      setPhase({ id, name: 'shown', cut })
    }
    // A frame later: the chart applies its reset for new data in its own frame.
    const schedule = () => {
      cancelAnimationFrame(frame)
      frame = requestAnimationFrame(attempt)
    }
    span.current = null
    // While older pages load, a move by the user gives up; afterwards it only ends the refitting.
    const stopWatching = onUserMove(chart, () => {
      moved = true
      if (!shown) clear()
    })
    const unsubscribe = store.subscribe((state, prev) => {
      if (
        !shown &&
        (state.stats?.firstTime !== prev.stats?.firstTime ||
          state.ready !== prev.ready ||
          state.dataKey !== prev.dataKey)
      )
        schedule()
    })
    // A panel that opens or a phone that turns changes the width: fit again.
    const resized = () => {
      if (shown) schedule()
    }
    chart.timeScale().subscribeSizeChange(resized)
    // The price labels take their room as counts, positions and plans arrive.
    const stopRoom = controller.labels.onRoom(resized)
    const ranged = () => {
      const range = chart.timeScale().getVisibleLogicalRange()
      const kept = span.current
      if (range && kept) {
        setInView(range.from <= kept.first + 1 && range.to >= kept.last - 1)
      }
    }
    chart.timeScale().subscribeVisibleLogicalRangeChange(ranged)
    retry.current = () => {
      if (!shown) schedule()
    }
    schedule()
    return () => {
      retry.current = null
      cancelAnimationFrame(frame)
      unsubscribe()
      stopWatching()
      chart.timeScale().unsubscribeSizeChange(resized)
      chart.timeScale().unsubscribeVisibleLogicalRangeChange(ranged)
      stopRoom()
    }
  }, [chart, controller, store, timeframe, instrument, request])

  // A last page may bring no bars: only the chart's own state says that there are no more.
  useEffect(() => retry.current?.(), [hasOlder, loadingOlder])

  // No chart name lies under the line, and no candle where the price pane reaches under it.
  const line = useRef<HTMLDivElement>(null)
  const failedLoad = phase?.name === 'loading' && olderFailed
  const visible = !!request && phase?.id === request.id && (inRow || !failedLoad)
  useEffect(() => {
    const el = line.current
    // A row beside the chart covers nothing of it.
    if (!el || !visible || inRow) return
    const measure = () => {
      const outer = el.parentElement!
      const y = outer.offsetTop + el.offsetTop
      controller.labels.setReserved('whole-count', [
        { x: outer.offsetLeft + el.offsetLeft, y, w: el.offsetWidth, h: el.offsetHeight },
      ])
      controller.setFooterTop(y)
    }
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(el)
    return () => {
      observer.disconnect()
      controller.labels.setReserved('whole-count', [])
      controller.setFooterTop(null)
    }
  }, [controller, visible, inRow])

  // A request that was taken up ends with the screen, carried out or not.
  useEffect(
    () => () => {
      if (useWholeCount.getState().done || started.current) useWholeCount.getState().clear()
    },
    [],
  )

  const view =
    visible && phase.name === 'shown' ? describe(counts, request.scenario, inView, phase.cut) : null
  const loading = visible && phase.name === 'loading' && !failedLoad
  const failedHere = visible && failedLoad
  const logged = !!view?.whole && logScale
  const size = phone ? 'h-10 px-3' : undefined

  const back = () => {
    controller.showLatest(former.current ?? 7)
    useWholeCount.getState().clear()
    chart.chartElement().closest<HTMLElement>('[tabindex]')?.focus({ preventScroll: true })
  }
  const normal = () => {
    useWholeCount.setState({ logScale: false })
    // The user may have turned their own log scale on meanwhile.
    if (useUi.getState().logScale) useUi.getState().toggleLogScale()
  }
  const content = (
    <div
      ref={line}
      className={
        visible
          ? cn(
              'flex flex-wrap items-center justify-center gap-x-3 gap-y-1 py-1 text-xs',
              inRow
                ? 'border-t px-3'
                : 'pointer-events-auto rounded-md border bg-chart-background/95 px-2',
            )
          : 'contents'
      }
    >
      {loading && <Loader2 className="size-3 animate-spin" aria-hidden />}
      {/* Always there, so that a screen reader hears what comes into it. */}
      <span role="status" className={phone && view ? 'basis-full text-center' : undefined}>
        {loading && 'Loading older prices to show the whole count'}
        {failedHere && 'Older prices could not be loaded'}
        {view?.text}
        {logged && (phone ? ', log scale' : ', on a log scale')}
      </span>
      {failedHere && (
        <Button size="xs" variant="outline" className={size} onClick={onRetry}>
          Try again
        </Button>
      )}
      {view?.offer && (
        <Button
          size="xs"
          variant="outline"
          className={size}
          onClick={() => useWholeCount.getState().show(view.offer!)}
        >
          Whole count
        </Button>
      )}
      {logged && (
        <Button size="xs" variant="outline" className={size} onClick={normal}>
          {phone ? 'Normal scale' : 'Use the normal scale'}
        </Button>
      )}
      {(view || failedHere) && (
        <Button size="xs" variant="secondary" className={size} onClick={back}>
          {phone ? 'Newest bars' : 'Back to the newest bars'}
        </Button>
      )}
    </div>
  )
  const testId = visible ? 'whole-count' : undefined
  if (inRow) return row && createPortal(<div data-testid={testId}>{content}</div>, row)
  return (
    <div
      className="pointer-events-none absolute right-16 bottom-20 left-2 z-10 flex justify-center"
      data-testid={testId}
    >
      {content}
    </div>
  )
}
