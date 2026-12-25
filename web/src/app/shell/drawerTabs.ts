import { Layers, ListChecks, Newspaper, type LucideIcon } from 'lucide-react'
import type { ComponentType } from 'react'

import { GapLedgerTab, NewsTab, PlanListTab } from '@/app/shell/lazyViews'
import type { DrawerTab } from '@/stores/ui'

export interface DrawerTabDef {
  value: DrawerTab
  label: string
  icon: LucideIcon
  Component: ComponentType
}

/** The bottom drawer's tabs. Later tasks swap each Component. */
export const DRAWER_TABS: readonly DrawerTabDef[] = [
  { value: 'gaps', label: 'Gaps', icon: Layers, Component: GapLedgerTab }, // #18
  { value: 'plans', label: 'Plans', icon: ListChecks, Component: PlanListTab }, // #27
  { value: 'news', label: 'News', icon: Newspaper, Component: NewsTab }, // #114
]
