import { MousePointerClick } from 'lucide-react'
import { Suspense } from 'react'

import { DETAIL_VIEWS } from '@/app/shell/detailViews'
import { EmptyState } from '@/components/EmptyState'
import { CardSkeleton } from '@/components/Skeletons'
import { useUi } from '@/stores/ui'

/** The details of the selected wave count, plan or gap. */
export function SelectionDetails() {
  const selection = useUi((s) => s.selection)
  if (!selection)
    return (
      <EmptyState compact icon={MousePointerClick} title="Nothing selected">
        Choose a wave count, plan or gap to see its details here.
      </EmptyState>
    )
  const { Component } = DETAIL_VIEWS[selection.kind]
  return (
    <Suspense fallback={<CardSkeleton />}>
      <Component id={selection.id} />
    </Suspense>
  )
}
