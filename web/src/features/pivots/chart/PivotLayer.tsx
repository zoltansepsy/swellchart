import { useEffect, useMemo, useState } from 'react'

import {
  useChart,
  useSeriesPrimitive,
  useSpots,
  useSummaryLine,
} from '@/features/chart/overlays/hooks'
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
  const [named, setNamed] = useState<readonly PivotMark[]>([])
  useEffect(() => primitive.listen(setNamed), [primitive])
  useEffect(() => primitive.setMarks(marks), [primitive, marks])
  const spots = useMemo(
    () =>
      pivotSpots(named, {
        x: (time) => {
          const logical = controller.timeToLogical(time)
          return logical === null ? null : controller.logicalToX(logical as Logical)
        },
        y: (price) => controller.candles.priceToCoordinate(price),
      }),
    [named, controller],
  )
  useSpots('pivots', spots)
  const source = useMemo<MarkSource>(
    () => ({
      group: 'Other',
      card: (id) => pivotCard(named, id, decimals),
      list: () => named.map((mark) => ({ id: pivotId(mark), price: mark.price })),
    }),
    [named, decimals],
  )
  useMarks('pivots', source)
  useSummaryLine('pivots', summary)
  return null
}
