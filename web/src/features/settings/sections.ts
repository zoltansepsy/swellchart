import {
  Bell,
  Eye,
  Gauge,
  ListFilter,
  Monitor,
  Percent,
  Send,
  SlidersHorizontal,
  Star,
  UserRound,
  Users,
  Wallet,
  type LucideIcon,
} from 'lucide-react'

import type { Me } from '@/features/auth/me'

export type SectionId =
  | 'account'
  | 'risk'
  | 'filters'
  | 'fees'
  | 'alerts'
  | 'display'
  | 'instruments'
  | 'telegram'
  | 'bybit'
  | 'analysis'
  | 'watched'
  | 'members'

export interface Section {
  id: SectionId
  label: string
  group: 'personal' | 'admin'
  description: string
  icon: LucideIcon
}

export const SECTIONS: readonly Section[] = [
  {
    id: 'account',
    label: 'Account',
    group: 'personal',
    description: 'Who you are signed in as',
    icon: UserRound,
  },
  {
    id: 'risk',
    label: 'Risk and sizing',
    group: 'personal',
    description: 'Your equity and how much a plan may risk',
    icon: Gauge,
  },
  {
    id: 'filters',
    label: 'Plan filters',
    group: 'personal',
    description: 'Which counts become plans',
    icon: ListFilter,
  },
  {
    id: 'fees',
    label: 'Fees and slippage',
    group: 'personal',
    description: "Costs included in every plan's risk",
    icon: Percent,
  },
  {
    id: 'alerts',
    label: 'Alerts',
    group: 'personal',
    description: 'What you are told about, and when',
    icon: Bell,
  },
  {
    id: 'display',
    label: 'Display',
    group: 'personal',
    description: 'How the app looks',
    icon: Monitor,
  },
  {
    id: 'instruments',
    label: 'Followed markets',
    group: 'personal',
    description: 'The markets you get plans and alerts for',
    icon: Star,
  },
  {
    id: 'telegram',
    label: 'Telegram',
    group: 'personal',
    description: 'Where alerts are sent',
    icon: Send,
  },
  {
    id: 'bybit',
    label: 'Bybit connection',
    group: 'personal',
    description: 'Read your equity, positions and fills',
    icon: Wallet,
  },
  {
    id: 'analysis',
    label: 'Analysis settings',
    group: 'admin',
    description: 'For experts: how the analysis runs, for everyone',
    icon: SlidersHorizontal,
  },
  {
    id: 'watched',
    label: 'Watched markets',
    group: 'admin',
    description: 'The markets that are analysed and offered to members',
    icon: Eye,
  },
  {
    id: 'members',
    label: 'Members',
    group: 'admin',
    description: 'Invite, reset and remove traders',
    icon: Users,
  },
]

export const visibleSections = (role: Me['role'] | undefined): Section[] =>
  SECTIONS.filter((s) => s.group === 'personal' || role === 'admin')

/** The section for a URL part; null for an unknown one, and for an admin one when not an admin. */
export function findSection(id: string | undefined, role: Me['role'] | undefined): Section | null {
  return visibleSections(role).find((s) => s.id === id) ?? null
}
