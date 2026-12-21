import { ListChecks } from 'lucide-react'

import { EmptyState } from '@/components/EmptyState'

export function PlansScreen() {
  return (
    <EmptyState icon={ListChecks} title="No trade plans yet">
      Plan cards with sizing, the liquidation check and the journal arrive with M6.
    </EmptyState>
  )
}
