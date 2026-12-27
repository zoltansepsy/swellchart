import { Loader2 } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'

import { Button } from '@/components/ui/button'
import { SPAN_MIN_BAR_SPACING } from '@/features/chart/controller'
import { useChart } from '@/features/chart/overlays/hooks'
import { onUserMove } from '@/features/chart/overlays/userMove'
import {
  countSpan,
  countStart,
  needsLogScale,
  useWholeCount,
} from '@/features/scenarios/chart/wholeCount'
import { useUi } from '@/stores/ui'

interface Phase {
  id: number
  name: 'loading' | 'shown'
  cut: boolean
}

/**
 * Carries out "show the whole count" on this chart: loads older pages until the count's first
 * point is in, zooms out to it, says so in one line and offers the way back. A child of the chart.
 * `olderFailed`: the chart's own line says that older bars could not be loaded.
 */
export function WholeCountLayer({
  olderFailed,
  hasOlder,
  loadingOlder,
}: {
  olderFailed: boolean
  hasOlder: boolean
  loadingOlder: boolean
}) {
  const { chart, controller, store, timeframe } = useChart()
  const request = useWholeCount((s) => s.request)
  const logScale = useWholeCount((s) => s.logScale)
  const instrument = useUi((s) => s.instrument)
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
      if (start < bars[0]!.time && controller.canLoadOlder) {
        setPhase({ id, name: 'loading', cut: false })
        controller.loadOlderBars()
        return
      }
      const first = controller.timeToLogical(start)!
      const span = countSpan(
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
      controller.showSpan(span.from, span.to)
      shown = true
      useWholeCount.setState({ done: true })
      // Older than anything the app can load is also "not all of it".
      setPhase({ id, name: 'shown', cut: span.cut || start < bars[0]!.time })
    }
    // A frame later: the chart applies its reset for new data in its own frame.
    const schedule = () => {
      cancelAnimationFrame(frame)
      frame = requestAnimationFrame(attempt)
    }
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
    }
  }, [chart, controller, store, timeframe, instrument, request])

  // A last page may bring no bars: only the chart's own state says that there are no more.
  useEffect(() => retry.current?.(), [hasOlder, loadingOlder])

  // No chart name lies under the line.
  const line = useRef<HTMLDivElement>(null)
  const visible =
    !!request && phase?.id === request.id && !(phase.name === 'loading' && olderFailed)
  useEffect(() => {
    const el = line.current
    if (!el) return
    const measure = () => {
      const outer = el.parentElement!
      controller.labels.setReserved('whole-count', [
        {
          x: outer.offsetLeft + el.offsetLeft,
          y: outer.offsetTop + el.offsetTop,
          w: el.offsetWidth,
          h: el.offsetHeight,
        },
      ])
    }
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(el)
    return () => {
      observer.disconnect()
      controller.labels.setReserved('whole-count', [])
    }
  }, [controller, visible])

  // A view that was carried out ends with the screen.
  useEffect(
    () => () => {
      if (useWholeCount.getState().done) useWholeCount.getState().clear()
    },
    [],
  )

  if (!request || phase?.id !== request.id) return null
  if (phase.name === 'loading' && olderFailed) return null

  const back = () => {
    controller.showLatest(former.current ?? 7)
    useWholeCount.getState().clear()
  }
  return (
    <div
      role="status"
      className="absolute right-16 bottom-20 left-2 z-10 flex justify-center"
      data-testid="whole-count"
    >
      <div
        ref={line}
        className="pointer-events-auto flex flex-wrap items-center justify-center gap-x-2 gap-y-1 rounded-md border bg-chart-background/95 px-2 py-1 text-xs"
      >
        {phase.name === 'loading' ? (
          <>
            <Loader2 className="size-3 animate-spin" aria-hidden />
            Loading older prices to show the whole count
          </>
        ) : (
          <>
            <span>
              {phase.cut ? 'The count starts before what fits here' : 'The whole count'}
              {logScale && ', on a log scale'}
            </span>
            {logScale && (
              <Button
                size="xs"
                variant="outline"
                onClick={() => useWholeCount.setState({ logScale: false })}
              >
                Use the normal scale
              </Button>
            )}
            <Button size="xs" variant="secondary" onClick={back}>
              Back to the newest bars
            </Button>
          </>
        )}
      </div>
    </div>
  )
}
