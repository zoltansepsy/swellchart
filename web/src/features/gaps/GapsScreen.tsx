import { Layers } from 'lucide-react'

import { EmptyState } from '@/components/EmptyState'

export function GapsScreen() {
  return (
    <EmptyState icon={Layers} title="No gaps yet">
      The CME gap ledger, fill statistics and the seed reconciliation arrive with M2.
    </EmptyState>
  )
}
