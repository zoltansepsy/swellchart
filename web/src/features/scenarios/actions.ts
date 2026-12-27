import { useNavigate } from 'react-router'

import { useReplay } from '@/features/mtf/replay/replayStore'
import { useWholeCount } from '@/features/scenarios/chart/wholeCount'
import { scenarioTitle } from '@/features/scenarios/format'
import type { Scenario } from '@/lib/contract'
import { useUi } from '@/stores/ui'

/** What a count's buttons do, shared by the inspector and the Scenarios screen. */
export function useCountActions() {
  const navigate = useNavigate()
  /** The chart of the count's market and timeframe, with the count selected. */
  const openOnChart = (s: Scenario) => {
    const ui = useUi.getState()
    ui.setInstrument(s.instrument)
    ui.setTimeframe(s.timeframe)
    void navigate('/chart')
    // Last: changing the instrument or the timeframe clears the selection.
    ui.select({ kind: 'scenario', id: s.scenario_id })
  }
  return {
    openOnChart,
    /**
     * "Show on chart": the whole count on the single live chart (a replay ends, the 2 × 2 grid
     * gives way, the wave layer is switched on).
     */
    showOnChart(s: Scenario) {
      useReplay.getState().exit()
      const ui = useUi.getState()
      if (ui.chartLayout !== 'single') ui.setChartLayout('single')
      if (!ui.showScenarios) useUi.setState({ showScenarios: true })
      openOnChart(s)
      // The sheet would cover the chart; the selection stays.
      if (useUi.getState().layoutMode === 'phone') useUi.getState().setDetailSheetOpen(false)
      useWholeCount.getState().show(s)
    },
    explain(s: Scenario) {
      useUi.getState().explain({
        kind: 'scenario',
        id: s.scenario_id,
        title: `${scenarioTitle(s)} (${s.timeframe})`,
      })
    },
  }
}
