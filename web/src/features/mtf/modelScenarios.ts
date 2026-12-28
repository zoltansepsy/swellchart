/** The counts of the multi-timeframe model, in the shape the rows read on the live chart. */
import type { CellCounts } from '@/features/mtf/summary'
import type { MtfModel } from '@/features/mtf/useMtfModel'
import type { ChartScenarios } from '@/features/scenarios/chart/useChartScenarios'
import { useUi } from '@/stores/ui'

export function modelScenarios(model: MtfModel, counts: CellCounts | null): ChartScenarios {
  const top = counts ? counts.shown.slice(0, 5) : []
  const chosen = counts?.highlighted ?? null
  return {
    status: model.status,
    error: null,
    retry: model.retry,
    all: counts?.shown ? [...counts.shown] : [],
    top,
    shown: counts ? [...counts.shown] : [],
    highlighted: chosen,
    // A count ranked below the fifth has its own chip.
    extra: chosen && !top.some((s) => s.scenario_id === chosen.scenario_id) ? chosen : null,
    select: (id) => useUi.getState().select({ kind: 'scenario', id }),
  }
}
