import { lazy, type ComponentType } from 'react'

import { GapDetailsView } from '@/app/shell/lazyViews'
import { PlanDetailsPlaceholder } from '@/app/shell/placeholders'
import type { SelectionKind } from '@/stores/ui'

export interface DetailView {
  title: string
  Component: ComponentType<{ id: string }>
}

/** What the inspector, side panel and phone sheet show for a selection. Each later task swaps one entry. */
// The scenario view reads the last close through the chart's candle module, which stays out of the
// main bundle (bundle.test.ts), so it loads on first use.
const ScenarioDetails = lazy(() =>
  import('@/features/scenarios/ScenarioDetails').then((m) => ({ default: m.ScenarioDetails })),
)

export const DETAIL_VIEWS: Record<SelectionKind, DetailView> = {
  scenario: { title: 'Scenario', Component: ScenarioDetails }, // #21
  plan: { title: 'Trade plan', Component: PlanDetailsPlaceholder }, // #27
  gap: { title: 'Gap', Component: GapDetailsView }, // #18
}
