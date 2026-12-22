import type { ComponentType } from 'react'

import { GapDetailsView } from '@/app/shell/lazyViews'
import { PlanDetailsPlaceholder, ScenarioDetailsPlaceholder } from '@/app/shell/placeholders'
import type { SelectionKind } from '@/stores/ui'

export interface DetailView {
  title: string
  Component: ComponentType<{ id: string }>
}

/** What the inspector, side panel and phone sheet show for a selection. Each later task swaps one entry. */
export const DETAIL_VIEWS: Record<SelectionKind, DetailView> = {
  scenario: { title: 'Scenario', Component: ScenarioDetailsPlaceholder }, // #21
  plan: { title: 'Trade plan', Component: PlanDetailsPlaceholder }, // #27
  gap: { title: 'Gap', Component: GapDetailsView }, // #18
}
