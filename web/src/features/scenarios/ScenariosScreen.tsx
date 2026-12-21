import { Waves } from 'lucide-react'

import { EmptyState } from '@/components/EmptyState'

export function ScenariosScreen() {
  return (
    <EmptyState icon={Waves} title="No scenarios yet">
      Wave counts per timeframe, with invalidation, targets and snapshot history, arrive with M4.
    </EmptyState>
  )
}
