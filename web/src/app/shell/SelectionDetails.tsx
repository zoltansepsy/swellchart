import { MousePointerClick } from 'lucide-react'

import { DETAIL_VIEWS } from '@/app/shell/detailViews'
import { EmptyState } from '@/components/EmptyState'
import { useUi } from '@/stores/ui'

/** The details of the selected scenario, plan or gap. */
export function SelectionDetails() {
  const selection = useUi((s) => s.selection)
  if (!selection)
    return (
      <EmptyState compact icon={MousePointerClick} title="Nothing selected">
        Choose a scenario, plan or gap to see its details here.
      </EmptyState>
    )
  const { Component } = DETAIL_VIEWS[selection.kind]
  return <Component id={selection.id} />
}
