import { useEffect, useMemo } from 'react'
import { useStore } from 'zustand'

import { CLICK_ORDER, nearest, useClickTarget } from '@/features/chart/clickTarget'
import {
  useChart,
  useLevels,
  useSeriesPrimitive,
  useSpots,
  useSummaryLine,
} from '@/features/chart/overlays/hooks'
import { useMarks, type MarkSource } from '@/features/chart/overlays/marks'
import { roadCard, roadLevels, roadSpots } from '@/features/roadmap/chart/marks'
import { boxId, parseRoadHit, roadDrawing, roadSummary } from '@/features/roadmap/chart/drawing'
import { RoadMapPrimitive } from '@/features/roadmap/chart/RoadMapPrimitive'
import type { RoadMap } from '@/lib/roadMaps'
import type { Logical } from 'lightweight-charts'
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

  const levels = useMemo(() => {
    if (!drawing) return []
    const from = controller.timeToLogical(drawing.path.now.time)
    return roadLevels(map, drawing, from ?? undefined)
  }, [map, drawing, controller])
  const spots = useMemo(
    () =>
      drawing
        ? roadSpots(map, drawing, {
            x: (t) => {
              const logical = controller.timeToLogical(t)
              return logical === null ? null : controller.logicalToX(logical as Logical)
            },
            y: (price) => controller.candles.priceToCoordinate(price),
            size: () => controller.chart.paneSize(0),
          })
        : [],
    [map, drawing, controller],
  )
  useLevels('roadmap', levels)
  useSpots('roadmap', spots)

  const source = useMemo<MarkSource | null>(
    () =>
      drawing && {
        group: 'Other',
        opens: (id) => parseRoadHit(id)?.mapId === map.id,
        card: (id) => roadCard(map, drawing, id),
        list: () => [
          ...levels,
          ...drawing.stages.map((s) => {
            const { low, high } = map.stages[s.number - 1]!
            return { id: boxId(map.id, s.number), price: high ?? low }
          }),
        ],
        select: () => useUi.getState().select({ kind: 'roadmap', id: String(map.id) }),
      },
    [map, drawing, levels],
  )
  useMarks('roadmap', source)

  useClickTarget({
    order: CLICK_ORDER.roadmap,
    touchHit: (x, y, reach) =>
      nearest([controller.labels.hitTest(x, y, 'roadmap', reach), primitive.hitTest(x, y, reach)]),
    onClick: (id) => {
      const hit = id === null ? null : parseRoadHit(id)
      // A cancel level's card says what it is; there is nothing to open.
      if (hit?.mapId !== map.id) return
      const ui = useUi.getState()
      if (hit.part === 'fit') ui.fitRoadMap(map.id)
      else ui.select({ kind: 'roadmap', id: String(map.id) })
    },
  })
  return null
}
