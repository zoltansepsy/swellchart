import { useChart } from '@/features/chart/overlays/hooks'
import { ROAD_TIMEFRAMES } from '@/features/roadmap/chart/layout'
import { RoadMapFitter } from '@/features/roadmap/chart/RoadMapFitter'
import { RoadMapOverlay } from '@/features/roadmap/chart/RoadMapOverlay'
import { useShownRoadMap } from '@/features/roadmap/chart/useShownRoadMap'
import type { Instrument } from '@/lib/market'

/**
 * The road map of this instrument, on 4h, 1d and 1w. Only the single live chart renders this, as
 * with plans.
 */
export function RoadMapLayer({ instrument }: { instrument: Instrument }) {
  const { timeframe } = useChart()
  const { map } = useShownRoadMap(instrument.key)
  if (!map) return null
  return (
    <>
      {ROAD_TIMEFRAMES.includes(timeframe) && <RoadMapOverlay key={map.id} map={map} />}
      <RoadMapFitter map={map} instrument={instrument.key} />
    </>
  )
}
