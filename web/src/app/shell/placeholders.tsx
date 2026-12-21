import { Layers, ListChecks, Waves } from 'lucide-react'

import { EmptyState } from '@/components/EmptyState'

/**
 * Stand-ins for the panels later tasks fill. Each is swapped out of detailViews.ts or
 * drawerTabs.ts by the task named in its comment. The headings differ from the screens' own, so
 * a screen's heading is never found twice.
 */

function Selected({ id }: { id: string }) {
  return <span className="price rounded-sm bg-muted px-1.5 py-0.5 text-xs">{id}</span>
}

export function ScenarioDetailsPlaceholder({ id }: { id: string }) {
  return (
    <EmptyState compact icon={Waves} title="Scenario details">
      <Selected id={id} /> Scenario details arrive with M4.
    </EmptyState>
  )
}

export function PlanDetailsPlaceholder({ id }: { id: string }) {
  return (
    <EmptyState compact icon={ListChecks} title="Plan details">
      <Selected id={id} /> Plan details arrive with M6.
    </EmptyState>
  )
}

export function GapDetailsPlaceholder({ id }: { id: string }) {
  return (
    <EmptyState compact icon={Layers} title="Gap details">
      <Selected id={id} /> Gap details arrive with M2.
    </EmptyState>
  )
}

export function GapLedgerPlaceholder() {
  return (
    <EmptyState compact icon={Layers} title="Gap ledger">
      Open gaps and fill status arrive with M2.
    </EmptyState>
  )
}

export function PlanListPlaceholder() {
  return (
    <EmptyState compact icon={ListChecks} title="Plan list">
      Open trade plans arrive with M6.
    </EmptyState>
  )
}
