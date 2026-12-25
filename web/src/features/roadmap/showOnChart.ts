import { useNavigate } from 'react-router'

import { useReplay } from '@/features/mtf/replay/replayStore'
import type { RoadMap } from '@/lib/roadMaps'
import { useUi } from '@/stores/ui'

/**
 * "Show on chart": the road map's market on the single live chart (the only one that draws it),
 * with the map selected and the view fitted to the whole of it.
 */
export function useShowRoadMapOnChart(): (map: RoadMap) => void {
  const navigate = useNavigate()
  return (map) => {
    const ui = useUi.getState()
    useReplay.getState().exit()
    if (ui.chartLayout !== 'single') ui.setChartLayout('single')
    ui.setInstrument(map.instrument)
    ui.select({ kind: 'roadmap', id: String(map.id) })
    ui.fitRoadMap(map.id)
    void navigate('/chart')
    // The sheet would cover the chart; the selection stays.
    if (useUi.getState().layoutMode === 'phone') useUi.getState().setDetailSheetOpen(false)
  }
}
