import { useStore } from 'zustand'

import { useChart } from '@/features/chart/overlays/hooks'
import { describeBand, type Band } from '@/features/gaps/chart/model'
import type { Gap } from '@/lib/gaps'
import { useInstruments } from '@/features/instruments/instruments'

/** A mouse-only card for the hovered band. Every fact is also in the inspector and the summary. */
export function GapHoverCard({
  owner,
  bands,
  gaps,
}: {
  owner: 'gaps' | 'fvgs'
  bands: readonly Band[]
  gaps: ReadonlyMap<number, Gap>
}) {
  const { store, decimals } = useChart()
  const instruments = useInstruments().data ?? []
  // The controller keeps the id under the pointer and its position in the chart store.
  const prefix = owner === 'gaps' ? 'gap:' : 'fvg:'
  const hovered = useStore(store, (s) => s.hovered)
  const hover = hovered && hovered.id.startsWith(prefix) ? hovered : null

  const band = hover ? bands.find((b) => b.id === hover.id) : undefined
  const gap = band ? gaps.get(band.gapId) : undefined
  if (!hover || !band || !gap) return null
  const lines = describeBand(
    band,
    gap,
    store.getState().latest?.bar.close ?? null,
    decimals,
    instruments,
  )
  return (
    <div
      aria-hidden
      className="pointer-events-none absolute z-20 max-w-64 rounded-md border bg-popover px-2 py-1 text-xs text-popover-foreground shadow-sm"
      style={{ left: hover.x + 12, top: hover.y + 12 }}
    >
      {lines.map((line, i) => (
        <div key={i} className={i === 0 ? 'font-medium' : 'price text-muted-foreground'}>
          {line}
        </div>
      ))}
    </div>
  )
}
