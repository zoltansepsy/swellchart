import { useStore } from 'zustand'

import { useChart } from '@/features/chart/overlays/hooks'
import { describePlanHit, parsePlanHit, type PlanSeries } from '@/features/plans/chart/drawing'
import type { Plan } from '@/lib/plans'

/** A mouse-only card for the hovered level. Every fact is also on the plan card. */
export function PlanHoverCard({ plan, series }: { plan: Plan; series: PlanSeries }) {
  const { store, controller, decimals } = useChart()
  const hovered = useStore(store, (s) => s.hovered)
  const hit = hovered ? parsePlanHit(hovered.id) : null
  if (!hovered || !hit || hit.planId !== plan.id) return null
  const lines = describePlanHit(plan, series, hit.part, controller.lastClose, decimals)
  return (
    <div
      aria-hidden
      className="pointer-events-none absolute z-20 max-w-64 rounded-md border bg-popover px-2 py-1 text-xs text-popover-foreground shadow-sm"
      style={{ left: hovered.x + 12, top: hovered.y + 12 }}
    >
      {lines.map((line, i) => (
        <div key={i} className={i === 0 ? 'font-medium' : 'price text-muted-foreground'}>
          {line}
        </div>
      ))}
    </div>
  )
}
