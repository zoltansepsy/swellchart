import { TriangleAlert } from 'lucide-react'

import { notEnded } from '@/features/plans/filters'
import { useTrendHistory } from '@/features/trend/api'
import { isBitcoinKey, isFlat, runAt } from '@/features/trend/text'
import type { Plan } from '@/lib/plans'

function Note({ asOf }: { asOf: string }) {
  const { data } = useTrendHistory()
  const run = data && runAt(data, asOf)
  if (!run || !isFlat(run.size_limit)) return null
  return (
    <p className="flex gap-2 text-sm">
      <TriangleAlert aria-hidden className="mt-0.5 size-4 shrink-0 text-warning" />
      <span className="min-w-0 break-words">
        <span className="font-medium">Against the trend filter:</span> it is flat for the day this
        plan was made, which means stand aside on the long side. The plan and its size are
        unchanged.
      </span>
    </p>
  )
}

/**
 * One line on a long Bitcoin plan that has not ended, made on a day the filter is flat. The history is as computed now,
 * so it does not claim what the filter showed then.
 */
export function PlanTrendNote({ plan }: { plan: Plan }) {
  if (!notEnded(plan.status) || plan.side !== 'long' || !isBitcoinKey(plan.analysis_instrument))
    return null
  return <Note asOf={plan.as_of} />
}
