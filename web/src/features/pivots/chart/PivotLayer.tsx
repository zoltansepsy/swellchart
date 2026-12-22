import { useEffect, useMemo } from 'react'

import { useSeriesPrimitive, useSummaryLine } from '@/features/chart/overlays/hooks'
import type { PivotMark } from '@/features/pivots/chart/model'
import { PivotPrimitive } from '@/features/pivots/chart/PivotPrimitive'

export function PivotLayer({
  marks,
  summary,
}: {
  marks: readonly PivotMark[]
  summary: string | null
}) {
  const primitive = useSeriesPrimitive(useMemo(() => new PivotPrimitive(), []))
  useEffect(() => primitive.setMarks(marks), [primitive, marks])
  useSummaryLine('pivots', summary)
  return null
}
