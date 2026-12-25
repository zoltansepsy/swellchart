import type { Logical } from 'lightweight-charts'
import { useEffect, useRef } from 'react'

import { useChart } from '@/features/chart/overlays/hooks'
import { fitRange, fitTimeframe } from '@/features/roadmap/chart/layout'
import type { RoadMap } from '@/lib/roadMaps'
import { useUi } from '@/stores/ui'

/**
 * Shows the whole map when asked: first the timeframe that can hold it, then, once the chart has
 * that timeframe's bars, the range. Once per request.
 */
export function RoadMapFitter({ map, instrument }: { map: RoadMap; instrument: string }) {
  const { chart, candles, store, controller, timeframe } = useChart()
  const fit = useUi((s) => s.roadMapFit)
  const done = useRef(0)
  const wanted = fit?.id === map.id ? fit : null

  useEffect(() => {
    if (!wanted || done.current === wanted.seq) return
    let frame = 0
    const attempt = () => {
      const state = store.getState()
      // Not before the chart holds this timeframe's bars.
      if (!state.ready || state.dataKey !== `${instrument}|${timeframe}` || !state.latest) return
      const lastTime = state.latest.bar.time
      if (wanted.timeframe === null) {
        const next = fitTimeframe({
          stages: map.stages,
          lastTime,
          width: chart.timeScale().width(),
          current: timeframe,
        })
        useUi.getState().resolveRoadMapFit(wanted.seq, next)
        return
      }
      if (wanted.timeframe !== timeframe) return
      // A frame later: the chart applies its reset for new data in its own frame, which would
      // undo an earlier range.
      cancelAnimationFrame(frame)
      frame = requestAnimationFrame(() => {
        const last = controller.timeToLogical(lastTime)
        if (last === null) return
        done.current = wanted.seq
        candles.priceScale().setAutoScale(true)
        const range = fitRange(timeframe, map.stages, lastTime, last)
        chart
          .timeScale()
          .setVisibleLogicalRange({ from: range.from as Logical, to: range.to as Logical })
      })
    }
    attempt()
    const unsubscribe = store.subscribe((state, prev) => {
      if (state.ready !== prev.ready || state.dataKey !== prev.dataKey) attempt()
    })
    return () => {
      cancelAnimationFrame(frame)
      unsubscribe()
    }
  }, [chart, candles, store, controller, timeframe, instrument, wanted, map.stages])
  return null
}
