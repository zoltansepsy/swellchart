import { useEffect, useMemo, useRef } from 'react'

import { useChart, useSeriesPrimitive, useSummaryLine } from '@/features/chart/overlays/hooks'
import { useMarks, type MarkSource } from '@/features/chart/overlays/marks'
import type { PivotMark } from '@/features/pivots/chart/model'
import { PivotPrimitive } from '@/features/pivots/chart/PivotPrimitive'
import { pivotCard, pivotId, pivotSpots } from '@/features/pivots/chart/spots'
import type { Logical } from 'lightweight-charts'

export function PivotLayer({
  marks,
  summary,
}: {
  marks: readonly PivotMark[]
  summary: string | null
}) {
  const primitive = useSeriesPrimitive(useMemo(() => new PivotPrimitive(), []))
  const { controller, decimals } = useChart()
  // Not React state: the names change while the chart is panned, and nothing is rendered.
  const named = useRef<readonly PivotMark[]>([])
  useEffect(() => {
    const where = {
      x: (time: number) => {
        const logical = controller.timeToLogical(time)
        return logical === null ? null : controller.logicalToX(logical as Logical)
      },
      y: (price: number) => controller.candles.priceToCoordinate(price),
    }
    const stop = primitive.listen((now) => {
      named.current = now
      controller.labels.setSpots('pivots', pivotSpots(now, where))
    })
    return () => {
      stop()
      controller.labels.setSpots('pivots', [])
    }
  }, [primitive, controller])
  useEffect(() => primitive.setMarks(marks), [primitive, marks])
  const source = useMemo<MarkSource>(
    () => ({
      group: 'Other',
      card: (id) => pivotCard(named.current, id, decimals),
      list: () => named.current.map((mark) => ({ id: pivotId(mark), price: mark.price })),
    }),
    [decimals],
  )
  useMarks('pivots', source)
  useSummaryLine('pivots', summary)
  return null
}
