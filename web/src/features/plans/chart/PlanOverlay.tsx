import type { UTCTimestamp } from 'lightweight-charts'
import { useEffect, useMemo, useRef } from 'react'

import { MAX_LOADED_BARS, TF_SECONDS } from '@/features/chart/candles'
import { CLICK_ORDER, nearest, useClickTarget, type TouchHit } from '@/features/chart/clickTarget'
import {
  useChart,
  useLevels,
  useSeriesPrimitive,
  useSummaryLine,
} from '@/features/chart/overlays/hooks'
import { revealBand } from '@/features/gaps/chart/reveal'
import { useMarks, type MarkSource } from '@/features/chart/overlays/marks'
import {
  describePlanHit,
  parsePlanHit,
  planDrawing,
  planSummary,
  type PlanSeries,
} from '@/features/plans/chart/drawing'
import { PlanPrimitive } from '@/features/plans/chart/PlanPrimitive'
import type { TermKey } from '@/features/help/terms'
import type { Plan } from '@/lib/plans'
import { useUi } from '@/stores/ui'

/** The chart's keys that move or zoom the view. */
const MOVE_KEYS = /^(ArrowLeft|ArrowRight|Home|End|\+|=|-)$/

/** Whose explanation the card of a part shows; the targets: 'target'. */
const TERMS_OF: Partial<Record<string, TermKey>> = {
  entry: 'entry',
  zone: 'entry',
  stop: 'stop',
  liq: 'liquidation',
}

/** Opens the plan's details again. */
function reopen() {
  const { selection, select } = useUi.getState()
  // The same object, so the chart does not scroll again.
  if (selection) select(selection)
}

/**
 * Draws one plan and wires its names, card, click and reveal. A new `revealKey` scrolls the chart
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
  const phone = useUi((s) => s.layoutMode === 'phone')
  useEffect(() => {
    // A phone's scale keeps the candles large: the plan's levels are pulled in by its one rule.
    primitive.setDrawing(phone ? { ...drawing, autoscale: null } : drawing)
    return () => primitive.setDrawing(null)
  }, [primitive, drawing, phone])
  useEffect(() => {
    if (!phone) return undefined
    controller.setPhoneLevels(
      'plan',
      drawing.levels.filter((l) => /:(entry|stop|t1)$/.test(l.id)).map((l) => l.price),
    )
    return () => controller.setPhoneLevels('plan', null)
  }, [controller, drawing, phone])
  useLevels('plans', drawing.levels)
  const source = useMemo<MarkSource>(
    () => ({
      group: 'Plan',
      opens: () => true,
      card: (id) => {
        const hit = parsePlanHit(id)
        if (hit?.planId !== plan.id) return null
        const [name, ...lines] = describePlanHit(
          plan,
          series,
          hit.part,
          controller.lastClose,
          decimals,
        )
        const term = TERMS_OF[hit.part] ?? 'target'
        return name ? { name, term, lines } : null
      },
      select: reopen,
      list: () => [
        // ≈ as on the chart: spot equivalents, and the liquidation, which is an estimate.
        ...drawing.levels.map(({ id, price }) => ({
          id,
          price,
          approximate: drawing.approximate || parsePlanHit(id)?.part === 'liq',
        })),
        ...drawing.bands
          .filter((band) => band.kind === 'zone')
          .map((band) => ({
            id: band.id,
            price: (band.low + band.high) / 2,
            approximate: drawing.approximate,
          })),
      ],
    }),
    [plan, series, drawing, controller, decimals],
  )
  useMarks('plans', source)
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
    const element = chart.chartElement()
    const host = element.closest('[data-chart-ready]') ?? element.parentElement
    const moved = (event: Event) => {
      if (event instanceof KeyboardEvent && !MOVE_KEYS.test(event.key)) return
      if (waiting) revealed.current = revealKey
    }
    const moves = ['pointerdown', 'wheel', 'keydown']
    for (const type of moves) host?.addEventListener(type, moved, { capture: true, passive: true })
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
      for (const type of moves) host?.removeEventListener(type, moved, { capture: true })
    }
  }, [chart, candles, store, controller, timeframe, revealKey, from, dataKey])

  // A click on a level opens the details again.
  useClickTarget({
    order: CLICK_ORDER.plans,
    touchHit: (x, y, reach) =>
      nearest([
        controller.labels.hitTest(x, y, 'plans', reach),
        primitive.hitTest(x, y, reach) as TouchHit | null,
      ]),
    onClick: (id) => {
      if (parsePlanHit(id)?.planId === plan.id) reopen()
    },
  })

  return null
}
