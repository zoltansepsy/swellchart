import { ListChecks } from 'lucide-react'

import { EmptyState } from '@/components/EmptyState'
import { ErrorState } from '@/components/ErrorState'
import { CardSkeleton } from '@/components/Skeletons'
import { Button } from '@/components/ui/button'
import { usePlan } from '@/features/plans/api'
import { PlanCard } from '@/features/plans/PlanCard'
import { useUi } from '@/stores/ui'

/** The selected plan in the inspector, the side panel and the phone sheet. */
export function PlanDetails({ id }: { id: string }) {
  const { plan, status, error, retry } = usePlan(id)
  if (plan) return <PlanCard key={plan.id} variant="panel" plan={plan} />
  if (status === 'missing') {
    return (
      <EmptyState
        compact
        icon={ListChecks}
        title="This plan was not found"
        action={
          <Button variant="outline" size="sm" onClick={() => useUi.getState().clearSelection()}>
            Clear selection
          </Button>
        }
      >
        None of your plans has this id.
      </EmptyState>
    )
  }
  if (status === 'error') return <ErrorState compact error={error} onRetry={retry} />
  return <CardSkeleton label="trade plan" />
}
