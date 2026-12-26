import type { LucideIcon } from 'lucide-react'
import {
  CandlestickChart,
  FlaskConical,
  Layers,
  ListChecks,
  Milestone,
  Newspaper,
  Settings,
  Wallet,
  Waves,
} from 'lucide-react'

export interface Screen {
  path: string
  label: string
  icon: LucideIcon
  /** Shown in the phone's bottom tab bar. */
  inTabBar: boolean
  /** In the desktop header although not in the phone's tab bar. */
  inHeader?: boolean
  /** Only while the member has a Bybit account connected. */
  whenConnected?: boolean
}

/** The screens of the spec (UI, alerts and API → Screens). The copilot is a drawer, not a screen. */
export const SCREENS: readonly Screen[] = [
  { path: '/chart', label: 'Chart', icon: CandlestickChart, inTabBar: true },
  { path: '/scenarios', label: 'Wave counts', icon: Waves, inTabBar: true },
  { path: '/plans', label: 'Plans', icon: ListChecks, inTabBar: true },
  { path: '/gaps', label: 'Gaps', icon: Layers, inTabBar: true },
  { path: '/backtests', label: 'Backtests', icon: FlaskConical, inTabBar: false, inHeader: true },
  { path: '/road-maps', label: 'Road maps', icon: Milestone, inTabBar: false, inHeader: true },
  // Not in the header, which is full at 1280 px: the drawer leads here.
  { path: '/news', label: 'News', icon: Newspaper, inTabBar: false },
  {
    path: '/account',
    label: 'Bybit',
    icon: Wallet,
    inTabBar: false,
    inHeader: true,
    whenConnected: true,
  },
  { path: '/settings', label: 'Settings', icon: Settings, inTabBar: false },
]
