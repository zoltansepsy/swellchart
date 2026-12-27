import type { UTCTimestamp } from 'lightweight-charts'
import { useEffect, useMemo, useRef } from 'react'

import { MAX_LOADED_BARS, TF_SECONDS } from '@/features/chart/candles'
import { CLICK_ORDER, useClickTarget, type TouchHit } from '@/features/chart/clickTarget'
import {
  useChart,
  usePriceTags,
  useSeriesPrimitive,
  useSummaryLine,
} from '@/features/chart/overlays/hooks'
import { onUserMove } from '@/features/chart/overlays/userMove'
import { revealBand } from '@/features/gaps/chart/reveal'
import {
  parsePlanHit,
  planDrawing,
  planSummary,
  type PlanSeries,
} from '@/features/plans/chart/drawing'
import { PlanHoverCard } from '@/features/plans/chart/PlanHoverCard'
import { PlanPrimitive } from '@/features/plans/chart/PlanPrimitive'
import type { Plan } from '@/lib/plans'
import { useUi } from '@/stores/ui'

/**
 * Draws one plan and wires its tags, click, hover and reveal. A new `revealKey` scrolls the chart
 * to the bar the plan was made at, once; null never scrolls.
 */
export function PlanOverlay({
  plan,
  series,
  revealKey,
}: {
  plan: Plan
  series: PlanSeries
  revealKey: unknown
}) {
  const { chart, candles, store, controller, decimals, timeframe } = useChart()
  const drawing = useMemo(() => planDrawing(plan, series), [plan, series])
  const primitive = useSeriesPrimitive(
    useMemo(
      () => new PlanPrimitive({ timeToLogical: (t) => controller.timeToLogical(t) }),
      [controller],
    ),
  )
  useEffect(() => {
    primitive.setDrawing(drawing)
    return () => primitive.setDrawing(null)
  }, [primitive, drawing])
  usePriceTags('plans', drawing.tags)
  useSummaryLine('plans', planSummary(plan, series, decimals))

  const revealed = useRef<unknown>(null)
  const from = drawing.from
  const dataKey = `${series === 'perp' ? plan.instrument : plan.analysis_instrument}|${timeframe}`
  useEffect(() => {
    if (revealKey === null) return
    // Scrolled to the oldest bar, waiting for the page that holds the plan.
    let waiting = false
    const attempt = () => {
      const state = store.getState()
      // Not before the chart holds this timeframe's bars: on a change the old ones are still on it.
      if (revealed.current === revealKey || !state.ready || state.dataKey !== dataKey) return
      if (state.latest === null) return
      const newest = state.latest.bar.time
      const reachable = from >= newest - MAX_LOADED_BARS * TF_SECONDS[timeframe]
      const result = revealBand(
        chart,
        candles,
        { from: from as UTCTimestamp },
        reachable && controller.canLoadOlder,
      )
      // 'older': the view went to the oldest bar; try again once the next page is in.
      waiting = result === 'older'
      if (!waiting) revealed.current = revealKey
    }
    // Moving the chart meanwhile drops the pending scroll: it must not pull the view back.
    const stopWatching = onUserMove(chart, () => {
      if (waiting) revealed.current = revealKey
    })
    // A frame later: the chart applies its reset for new data in its own frame, which would undo
    // an earlier scroll.
    let frame = 0
    const schedule = () => {
      cancelAnimationFrame(frame)
      frame = requestAnimationFrame(attempt)
    }
    schedule()
    const unsubscribe = store.subscribe((state, prev) => {
      if (
        state.stats?.firstTime !== prev.stats?.firstTime ||
        state.ready !== prev.ready ||
        state.dataKey !== prev.dataKey
      )
        schedule()
    })
    return () => {
      cancelAnimationFrame(frame)
      unsubscribe()
      stopWatching()
    }
  }, [chart, candles, store, controller, timeframe, revealKey, from, dataKey])

  // A click on a level opens the details again.
  useClickTarget({
    order: CLICK_ORDER.plans,
    touchHit: (x, y, reach) => primitive.hitTest(x, y, reach) as TouchHit | null,
    onClick: (id) => {
      if (parsePlanHit(id)?.planId !== plan.id) return
      const { selection, select } = useUi.getState()
      // The same object, so the chart does not scroll again.
      if (selection) select(selection)
    },
  })

  return <PlanHoverCard plan={plan} series={series} />
}
