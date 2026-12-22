import { usePlan } from '@/features/plans/api'
import { seriesFor } from '@/features/plans/chart/drawing'
import { PlanOverlay } from '@/features/plans/chart/PlanOverlay'
import type { Instrument } from '@/lib/market'
import { useUi } from '@/stores/ui'

/**
 * The selected plan on its perpetual or analysed series; nothing for any other market. Only the
 * single live chart renders this: a plan is about now, so the grid and replay draw none.
 */
export function PlanLayer({ instrument }: { instrument: Instrument }) {
  const selection = useUi((s) => s.selection)
  const { plan } = usePlan(selection?.kind === 'plan' ? selection.id : null)
  const series = plan ? seriesFor(plan, instrument.key) : null
  if (!plan || !series) return null
  return <PlanOverlay key={plan.id} plan={plan} series={series} revealKey={selection} />
}
