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
import { PositionPrimitive } from './PositionPrimitive'
import { useDrawnPositions } from './useDrawn'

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
    const onClick = (param: Parameters<Parameters<typeof chart.subscribeClick>[0]>[0]) => {
      const id =
        param.hoveredInfo?.objectId ?? param.hoveredObjectId ?? store.getState().hovered?.id
      setPinned(
        typeof id === 'string' && param.point && parsePositionHit(id)
          ? { id, x: param.point.x, y: param.point.y }
          : null,
      )
    }
    chart.subscribeClick(onClick)
    return () => chart.unsubscribeClick(onClick)
  }, [chart, store])

  return <PositionHoverCard positions={positions} options={options} pinned={pinned} />
}
