import type { LucideIcon } from 'lucide-react'
import { CandlestickChart, FlaskConical, Layers, ListChecks, Settings, Waves } from 'lucide-react'

export interface Screen {
  path: string
  label: string
  icon: LucideIcon
  /** Shown in the phone's bottom tab bar. */
  inTabBar: boolean
  /** In the desktop header although not in the phone's tab bar. */
  inHeader?: boolean
}

/** The screens of the spec (UI, alerts and API → Screens). The copilot is a drawer, not a screen. */
export const SCREENS: readonly Screen[] = [
  { path: '/chart', label: 'Chart', icon: CandlestickChart, inTabBar: true },
  { path: '/scenarios', label: 'Scenarios', icon: Waves, inTabBar: true },
  { path: '/plans', label: 'Plans', icon: ListChecks, inTabBar: true },
  { path: '/gaps', label: 'Gaps', icon: Layers, inTabBar: true },
  { path: '/backtests', label: 'Backtests', icon: FlaskConical, inTabBar: false, inHeader: true },
  { path: '/settings', label: 'Settings', icon: Settings, inTabBar: false },
]
