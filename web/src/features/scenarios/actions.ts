import { useNavigate } from 'react-router'

import { scenarioTitle } from '@/features/scenarios/format'
import type { Scenario } from '@/lib/contract'
import { useUi } from '@/stores/ui'

/** What a count's buttons do, shared by the inspector and the Scenarios screen. */
export function useCountActions() {
  const navigate = useNavigate()
  return {
    showOnChart(s: Scenario) {
      const ui = useUi.getState()
      ui.setInstrument(s.instrument)
      ui.setTimeframe(s.timeframe)
      void navigate('/chart')
      // Last: changing the instrument or the timeframe clears the selection.
      ui.select({ kind: 'scenario', id: s.scenario_id })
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
