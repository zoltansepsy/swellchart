import { useQuery } from '@tanstack/react-query'

import { queryKeys } from '@/lib/queryKeys'
import {
  fetchAgreement,
  fetchZoneMeasure,
  type ActiveStage,
  type RoadMap,
  type Zone,
} from '@/lib/roadMaps'

// Under the analysis root: new counts and gaps refresh both. Imports no chart code.

/** The stage being compared is in the key, so that a stage change or an edit asks again. */
export function agreementKey(map: RoadMap, active: ActiveStage) {
  const stage = map.stages[active.number - 1]!
  return [
    ...queryKeys.analysis,
    'road-map',
    map.id,
    { number: active.number, direction: stage.direction, low: stage.low, high: stage.high },
  ] as const
}

export const zoneKey = (zone: Zone) => [...queryKeys.analysis, 'zone-measure', zone] as const

export function useAgreement(map: RoadMap, active: ActiveStage) {
  return useQuery({
    queryKey: agreementKey(map, active),
    queryFn: ({ signal }) => fetchAgreement(map.id, signal),
    staleTime: 60_000,
    refetchInterval: 300_000,
  })
}

export function useZoneMeasure(zone: Zone) {
  return useQuery({
    queryKey: zoneKey(zone),
    queryFn: ({ signal }) => fetchZoneMeasure(zone, signal),
    staleTime: 60_000,
  })
}
