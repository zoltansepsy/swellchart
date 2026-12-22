import type { UTCTimestamp } from 'lightweight-charts'
import { useEffect, useMemo, useRef } from 'react'

import { MAX_LOADED_BARS, TF_SECONDS } from '@/features/chart/candles'
import {
  useChart,
  usePriceTags,
  useSeriesPrimitive,
  useSummaryLine,
} from '@/features/chart/overlays/hooks'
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
      if (result !== 'older') revealed.current = revealKey
    }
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
    }
  }, [chart, candles, store, controller, timeframe, revealKey, from, dataKey])

  // A click on a level opens the details again.
  const planId = plan.id
  useEffect(() => {
    const onClick = (param: Parameters<Parameters<typeof chart.subscribeClick>[0]>[0]) => {
      // A touch tap may arrive without hover info: fall back to what the pointer was last over.
      const id =
        param.hoveredInfo?.objectId ?? param.hoveredObjectId ?? store.getState().hovered?.id
      if (parsePlanHit(id)?.planId !== planId) return
      const { selection, select } = useUi.getState()
      // The same object, so the chart does not scroll again.
      if (selection) select(selection)
    }
    chart.subscribeClick(onClick)
    return () => chart.unsubscribeClick(onClick)
  }, [chart, store, planId])

  return <PlanHoverCard plan={plan} series={series} />
}
