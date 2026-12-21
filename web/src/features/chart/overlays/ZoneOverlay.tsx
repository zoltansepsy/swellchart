import { useEffect, useMemo } from 'react'

import { useSeriesPrimitive } from '@/features/chart/overlays/hooks'
import { ZonePrimitive, type Zone } from '@/features/chart/overlays/ZonePrimitive'

/** Draws price bands on the chart: the example overlay (see README.md). */
export function ZoneOverlay({ zones }: { zones: readonly Zone[] }) {
  const primitive = useSeriesPrimitive(useMemo(() => new ZonePrimitive(), []))
  useEffect(() => {
    primitive.setZones(zones)
  }, [primitive, zones])
  return null
}
