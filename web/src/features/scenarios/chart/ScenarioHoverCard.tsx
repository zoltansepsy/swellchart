import { useStore } from 'zustand'

import { useChart } from '@/features/chart/overlays/hooks'
import { describeObject } from '@/features/scenarios/chart/drawing'
import type { Scenario } from '@/lib/contract'

const OFFSET = 12
/** Wider than the card ever gets (max-w-xs), so a flip never leaves the chart. */
const CARD_WIDTH = 288

/**
 * What the pointer is over, as a card beside it. Mouse only (aria-hidden): the same facts are in
 * the picker, the inspector and the chart's screen-reader summary.
 */
export function ScenarioHoverCard({ shown }: { shown: readonly Scenario[] }) {
  const { store, chart, decimals, controller } = useChart()
  const hovered = useStore(store, (s) => s.hovered)
  const text = hovered ? describeObject(hovered.id, shown, decimals, controller.lastClose) : null
  if (!hovered || !text) return null
  const width = chart.chartElement().clientWidth
  const flip = hovered.x + OFFSET + CARD_WIDTH > width
  return (
    <div
      aria-hidden
      className="pointer-events-none absolute z-20 max-w-xs rounded-md border bg-popover px-2 py-1 text-xs text-popover-foreground shadow-sm"
      style={{
        top: hovered.y + OFFSET,
        ...(flip
          ? { right: Math.max(0, width - hovered.x + OFFSET) }
          : { left: hovered.x + OFFSET }),
      }}
    >
      {text}
    </div>
  )
}
