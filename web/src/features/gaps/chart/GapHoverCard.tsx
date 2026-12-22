import { useEffect, useState } from 'react'

import { useChart } from '@/features/chart/overlays/hooks'
import { describeBand, type Band } from '@/features/gaps/chart/model'
import type { Gap } from '@/lib/gaps'
import { useInstruments } from '@/features/instruments/instruments'

interface Hover {
  id: string
  x: number
  y: number
}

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
  const { chart, store, decimals } = useChart()
  const instruments = useInstruments().data ?? []
  const [hover, setHover] = useState<Hover | null>(null)

  useEffect(() => {
    const prefix = owner === 'gaps' ? 'gap:' : 'fvg:'
    let frame = 0
    let pending: { id: unknown; x: number; y: number } | null = null
    const flush = () => {
      frame = 0
      const p = pending
      pending = null
      if (!p) return
      const id = typeof p.id === 'string' && p.id.startsWith(prefix) ? p.id : null
      setHover((cur) => {
        if (id === null) return cur === null ? cur : null
        return cur && cur.id === id && cur.x === p.x && cur.y === p.y ? cur : { id, x: p.x, y: p.y }
      })
    }
    const onMove = (param: Parameters<Parameters<typeof chart.subscribeCrosshairMove>[0]>[0]) => {
      const id = param.hoveredInfo?.objectId ?? param.hoveredObjectId
      pending = { id, x: param.point?.x ?? 0, y: param.point?.y ?? 0 }
      if (!frame) frame = requestAnimationFrame(flush)
    }
    chart.subscribeCrosshairMove(onMove)
    return () => {
      chart.unsubscribeCrosshairMove(onMove)
      if (frame) cancelAnimationFrame(frame)
    }
  }, [chart, owner])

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
