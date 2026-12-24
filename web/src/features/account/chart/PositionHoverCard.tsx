import { useStore } from 'zustand'

import type { ChartPosition } from '@/features/account/queries'
import { useChart } from '@/features/chart/overlays/hooks'
import { describePositionHit, parsePositionHit, type DrawOptions } from './drawing'

export interface PinnedHit {
  id: string
  x: number
  y: number
}

/** The card of the hovered or tapped line. The same facts are on the account screen. */
export function PositionHoverCard({
  positions,
  options,
  pinned,
}: {
  positions: readonly ChartPosition[]
  options: DrawOptions
  pinned: PinnedHit | null
}) {
  const { store, controller } = useChart()
  const hovered = useStore(store, (s) => s.hovered)
  // What the pointer is over wins over what was tapped.
  const shown = hovered && parsePositionHit(hovered.id) ? hovered : pinned
  const hit = shown ? parsePositionHit(shown.id) : null
  if (!shown || !hit) return null
  const position = positions.find((p) => p.symbol === hit.symbol && p.position_idx === hit.idx)
  if (!position) return null
  const lines = describePositionHit(position, hit.part, hit.n, {
    ...options,
    lastClose: controller.lastClose,
  })
  if (lines.length === 0) return null
  return (
    <div
      aria-hidden
      data-testid="position-card"
      className="pointer-events-none absolute z-20 max-w-64 rounded-md border bg-popover px-2 py-1 text-xs text-popover-foreground shadow-sm"
      // Lines are hit near the right edge too: the card opens to the left there.
      style={
        shown.x > controller.chart.timeScale().width() / 2
          ? { right: `calc(100% - ${shown.x - 12}px)`, top: shown.y + 12 }
          : { left: shown.x + 12, top: shown.y + 12 }
      }
    >
      {lines.map((line, i) => (
        <div key={i} className={i === 0 ? 'font-medium' : 'price text-muted-foreground'}>
          {line}
        </div>
      ))}
    </div>
  )
}
