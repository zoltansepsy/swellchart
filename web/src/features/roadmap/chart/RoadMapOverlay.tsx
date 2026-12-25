import { useEffect, useMemo } from 'react'
import { useStore } from 'zustand'

import { CLICK_ORDER, useClickTarget } from '@/features/chart/clickTarget'
import { useChart, useSeriesPrimitive, useSummaryLine } from '@/features/chart/overlays/hooks'
import { parseRoadHit, roadDrawing, roadSummary } from '@/features/roadmap/chart/drawing'
import { RoadMapPrimitive } from '@/features/roadmap/chart/RoadMapPrimitive'
import type { RoadMap } from '@/lib/roadMaps'
import { useUi } from '@/stores/ui'

/** Draws one road map and wires its clicks. */
export function RoadMapOverlay({ map }: { map: RoadMap }) {
  const { controller, store } = useChart()
  const time = useStore(store, (s) => s.latest?.bar.time ?? null)
  const close = useStore(store, (s) => s.latest?.bar.close ?? null)
  const whole = useUi((s) => s.roadMapFit?.id === map.id)
  const primitive = useSeriesPrimitive(
    useMemo(
      () =>
        new RoadMapPrimitive({
          timeToLogical: (t) => controller.timeToLogical(t),
          logicalToX: (i) => controller.logicalToX(i),
        }),
      [controller],
    ),
  )
  const drawing = useMemo(
    () =>
      time === null || close === null ? null : roadDrawing(map, { time, price: close }, whole),
    [map, time, close, whole],
  )
  useEffect(() => primitive.setDrawing(drawing), [primitive, drawing])
  useEffect(() => () => primitive.setDrawing(null), [primitive])
  useSummaryLine('roadmap', roadSummary(map))

  useClickTarget({
    order: CLICK_ORDER.roadmap,
    touchHit: (x, y, reach) => primitive.hitTest(x, y, reach),
    onClick: (id) => {
      const hit = id === null ? null : parseRoadHit(id)
      if (hit?.mapId !== map.id) return
      const ui = useUi.getState()
      if (hit.part === 'fit') ui.fitRoadMap(map.id)
      else ui.select({ kind: 'roadmap', id: String(map.id) })
    },
  })
  return null
}
