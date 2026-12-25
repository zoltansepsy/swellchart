import { useEffect, useMemo } from 'react'

import { useChart, useSeriesPrimitive } from '@/features/chart/overlays/hooks'
import type { StripSpan } from '@/features/trend/chart/strip'
import { TrendStripPrimitive } from '@/features/trend/chart/TrendStripPrimitive'

/** The strip on the chart around it. */
export function TrendStripOverlay({ spans }: { spans: readonly StripSpan[] }) {
  const { controller } = useChart()
  const primitive = useSeriesPrimitive(
    useMemo(() => new TrendStripPrimitive(controller), [controller]),
  )
  useEffect(() => primitive.setSpans(spans), [primitive, spans])
  return null
}
