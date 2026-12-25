import { baseSymbol } from '@/features/gaps/chart/markets'
import { useRoadMaps } from '@/features/roadmap/api'
import type { RoadMap } from '@/lib/roadMaps'
import { useUi } from '@/stores/ui'

export interface ShownRoadMap {
  /** The road map drawn on this instrument. */
  map: RoadMap | null
  /** Else the newest active one of the same coin on another instrument. */
  elsewhere: RoadMap | null
}

/**
 * The selected road map if it is on this instrument, else the newest active one on it. A query
 * that failed shows nothing: it never breaks the chart.
 */
export function useShownRoadMap(instrument: string): ShownRoadMap {
  const enabled = useUi((s) => s.showRoadMap)
  const selection = useUi((s) => s.selection)
  const maps = useRoadMaps({ enabled }).data?.road_maps
  if (!enabled || !maps) return { map: null, elsewhere: null }
  const here = maps.filter((m) => m.instrument === instrument)
  const selected =
    selection?.kind === 'roadmap' ? here.find((m) => String(m.id) === selection.id) : undefined
  const map = selected ?? here.find((m) => m.status === 'active') ?? null
  const coin = (key: string) => baseSymbol(key.split('@')[0]!)
  const elsewhere = map
    ? null
    : (maps.find((m) => m.status === 'active' && coin(m.instrument) === coin(instrument)) ?? null)
  return { map, elsewhere }
}
