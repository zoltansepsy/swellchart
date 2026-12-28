/** The counts of the multi-timeframe model, in the shape the rows read on the live chart. */
import type { CellCounts } from '@/features/mtf/summary'
import type { MtfModel } from '@/features/mtf/useMtfModel'
import type { ChartScenarios } from '@/features/scenarios/chart/useChartScenarios'
import { useUi } from '@/stores/ui'

export function modelScenarios(model: MtfModel, counts: CellCounts | null): ChartScenarios {
  return {
    status: model.status,
    error: null,
    retry: model.retry,
    all: counts?.shown ? [...counts.shown] : [],
    top: counts ? counts.shown.slice(0, 5) : [],
    shown: counts ? [...counts.shown] : [],
    highlighted: counts?.highlighted ?? null,
    extra: null,
    select: (id) => useUi.getState().select({ kind: 'scenario', id }),
  }
}
