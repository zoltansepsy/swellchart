import { Layers, ListChecks, type LucideIcon } from 'lucide-react'
import type { ComponentType } from 'react'

import { GapLedgerTab } from '@/app/shell/lazyViews'
import { PlanListPlaceholder } from '@/app/shell/placeholders'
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
  { value: 'plans', label: 'Plans', icon: ListChecks, Component: PlanListPlaceholder }, // #27
]
