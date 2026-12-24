import { useEffect, useMemo, useState } from 'react'

import {
  useChart,
  usePriceTags,
  useSeriesPrimitive,
  useSummaryLine,
} from '@/features/chart/overlays/hooks'
import type { ChartPosition } from '@/features/account/queries'
import type { MarginMode } from '@/lib/account'
import type { Instrument } from '@/lib/market'
import { parsePositionHit, positionDrawing, positionSummary } from './drawing'
import { PositionHoverCard, type PinnedHit } from './PositionHoverCard'
import { PositionPrimitive, TOUCH_HIT } from './PositionPrimitive'
import { useDrawnPositions } from './useDrawn'

/** How far a pointer goes, in px, before it counts as panning. */
const DRAG = 8

/**
 * The open Bybit positions on their own market, at exact prices. Another chart of the same coin
 * shows a chip instead. Only the single live chart renders this: a position is about now.
 */
export function PositionLayer({ instrument }: { instrument: Instrument }) {
  const drawn = useDrawnPositions()
  const key = instrument.key
  const here = useMemo(
    () => drawn?.positions.filter((p) => p.instrument === key) ?? [],
    [drawn?.positions, key],
  )
  if (!drawn || here.length === 0) return null
  return <PositionOverlay positions={here} asOf={drawn.asOf} marginMode={drawn.marginMode} />
}

function PositionOverlay({
  positions,
  asOf,
  marginMode,
}: {
  positions: ChartPosition[]
  asOf: string | null
  marginMode: MarginMode | null
}) {
  const { chart, store, decimals } = useChart()
  const options = useMemo(() => ({ asOf, marginMode, decimals }), [asOf, marginMode, decimals])
  const drawing = useMemo(() => positionDrawing(positions, options), [positions, options])
  const primitive = useSeriesPrimitive(useMemo(() => new PositionPrimitive(), []))
  useEffect(() => primitive.setDrawing(drawing), [primitive, drawing])
  usePriceTags('positions', drawing.tags)
  useSummaryLine('positions', positionSummary(positions, options))

  // A tap or click pins the card until the next one elsewhere: touch has no hover.
  const [pinned, setPinned] = useState<PinnedHit | null>(null)
  useEffect(() => {
    const element = chart.chartElement()
    // The library's click says no pointer type: the press that led to it does.
    let down: { x: number; y: number; touch: boolean } | null = null
    const onDown = (e: PointerEvent) => {
      down = {
        x: e.clientX,
        y: e.clientY,
        touch: e.pointerType === 'touch' || e.pointerType === 'pen',
      }
    }
    // A drag or the wheel moves the chart from under a pinned card.
    const onMove = (e: PointerEvent) => {
      if (!down || (e.pointerType === 'mouse' && e.buttons === 0)) return
      if (Math.hypot(e.clientX - down.x, e.clientY - down.y) > DRAG) setPinned(null)
    }
    const onWheel = () => setPinned(null)
    element.addEventListener('pointerdown', onDown, true)
    element.addEventListener('pointermove', onMove, true)
    element.addEventListener('wheel', onWheel, { capture: true, passive: true })
    const onClick = (param: Parameters<Parameters<typeof chart.subscribeClick>[0]>[0]) => {
      const point = param.point
      // A finger moves no crosshair, so what the library says is hovered is nothing, or what a long
      // press left behind: a tap asks the lines themselves. Only the first pane has them. A mouse
      // always has fresh hover, which may name another overlay's line.
      const id: unknown = !down?.touch
        ? (param.hoveredInfo?.objectId ?? param.hoveredObjectId ?? store.getState().hovered?.id)
        : point && (param.paneIndex ?? 0) === 0
          ? primitive.hitTest(point.x, point.y, TOUCH_HIT)?.externalId
          : undefined
      setPinned(
        typeof id === 'string' && point && parsePositionHit(id)
          ? { id, x: point.x, y: point.y }
          : null,
      )
    }
    chart.subscribeClick(onClick)
    return () => {
      chart.unsubscribeClick(onClick)
      element.removeEventListener('pointerdown', onDown, true)
      element.removeEventListener('pointermove', onMove, true)
      element.removeEventListener('wheel', onWheel, true)
    }
  }, [chart, store, primitive])

  return <PositionHoverCard positions={positions} options={options} pinned={pinned} />
}
