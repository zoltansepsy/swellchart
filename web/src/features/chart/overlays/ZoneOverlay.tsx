import { useEffect, useMemo } from 'react'

import { useSeriesPrimitive } from '@/features/chart/overlays/hooks'
import { ZonePrimitive, type Zone } from '@/features/chart/overlays/ZonePrimitive'

/** Draws price bands on the chart: the example overlay (see README.md). */
export function ZoneOverlay({
  zones,
  primitive: given,
}: {
  zones: readonly Zone[]
  /** For an owner that hit-tests the bands itself; it must be the same object on every render. */
  primitive?: ZonePrimitive
}) {
  const primitive = useSeriesPrimitive(useMemo(() => given ?? new ZonePrimitive(), [given]))
  useEffect(() => {
    primitive.setZones(zones)
  }, [primitive, zones])
  return null
}
