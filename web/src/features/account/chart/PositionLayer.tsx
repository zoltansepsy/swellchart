import { useMemo } from 'react'

import { CLICK_ORDER, useClickTarget } from '@/features/chart/clickTarget'
import { useChart, useLevels, useSummaryLine } from '@/features/chart/overlays/hooks'
import { useMarks, type MarkSource } from '@/features/chart/overlays/marks'
import type { ChartPosition } from '@/features/account/queries'
import type { TermKey } from '@/features/help/terms'
import type { MarginMode } from '@/lib/account'
import type { Instrument } from '@/lib/market'
import {
  describePositionHit,
  estimated,
  parsePositionHit,
  positionLevels,
  positionSummary,
  positionWarnings,
  type PositionPart,
} from './drawing'
import { useDrawnPositions } from './useDrawn'

const TERM: Record<PositionPart, TermKey> = {
  entry: 'your-entry',
  stop: 'your-stop',
  tp: 'your-take-profit',
  liq: 'your-liquidation',
}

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
  const { controller, decimals } = useChart()
  const options = useMemo(() => ({ asOf, marginMode, decimals }), [asOf, marginMode, decimals])
  const levels = useMemo(() => positionLevels(positions, options), [positions, options])
  useLevels('positions', levels)
  useSummaryLine('positions', positionSummary(positions, options))

  const source = useMemo<MarkSource>(
    () => ({
      group: 'Yours',
      card: (id) => {
        const hit = parsePositionHit(id)
        const p = positions.find((p) => p.symbol === hit?.symbol && p.position_idx === hit.idx)
        if (!hit || !p) return null
        const [name, ...lines] = describePositionHit(p, hit.part, hit.n, {
          ...options,
          lastClose: controller.lastClose,
        })
        const warnings = positionWarnings(p, hit.part, options)
        return name ? { name, term: TERM[hit.part], lines, warnings } : null
      },
      list: () =>
        levels.map(({ id, price }) => ({
          id,
          price,
          approximate: parsePositionHit(id)?.part === 'liq' && estimated(options.marginMode),
        })),
    }),
    [positions, options, levels, controller],
  )
  useMarks('positions', source)
  // Its own lines and names first, where another layer's are as near.
  useClickTarget({
    order: CLICK_ORDER.positions,
    touchHit: (x, y, reach) => controller.labels.hitTest(x, y, 'positions', reach),
    onClick: () => {},
  })
  return null
}
