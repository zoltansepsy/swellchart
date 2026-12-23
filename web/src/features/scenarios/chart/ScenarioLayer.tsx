import { useEffect, useMemo } from 'react'

import { ZoneOverlay } from '@/features/chart/overlays/ZoneOverlay'
import {
  usePriceTags,
  useReadoutSlot,
  useSeriesPrimitive,
  useChart,
  useSummaryLine,
} from '@/features/chart/overlays/hooks'
import {
  buildDrawing,
  liveEnds,
  nearestTarget,
  parseObjectId,
  summarySentence,
} from '@/features/scenarios/chart/drawing'
import { hasLevel } from '@/features/scenarios/format'
import { ScenarioHoverCard } from '@/features/scenarios/chart/ScenarioHoverCard'
import { WavePrimitive } from '@/features/scenarios/chart/WavePrimitive'
import type { Scenario } from '@/lib/contract'
import { useUi } from '@/stores/ui'

interface ScenarioLayerProps {
  /** The counts to draw: the top five, and the highlighted one when it ranks lower. */
  shown: readonly Scenario[]
  highlighted: Scenario | null
  /** How many counts are stored for the timeframe (for "count 3 of 8"); defaults to `shown`. */
  total?: number
}

/**
 * The wave counts as a chart overlay (#21): lines, pills, the invalidation line, target bands, axis
 * tags, readout levels, the screen-reader sentence and click and hover handling. Render it as a
 * child of the chart (ChartView's `overlays`).
 */
export function ScenarioLayer({ shown, highlighted, total }: ScenarioLayerProps) {
  const { controller, chart, store, decimals } = useChart()
  const drawing = useMemo(() => buildDrawing(shown, highlighted), [shown, highlighted])
  const primitive = useSeriesPrimitive(
    useMemo(
      () => new WavePrimitive({ timeToLogical: (t) => controller.timeToLogical(t) }),
      [controller],
    ),
  )

  useEffect(() => {
    primitive.setDrawing(drawing)
  }, [primitive, drawing])

  // The live end of the wave in progress and the reference price follow the newest bar.
  useEffect(() => {
    const sync = () => {
      primitive.setLiveEnds(liveEnds(drawing, (t, side) => controller.extremeSince(t, side)))
      primitive.setReference(controller.lastClose)
    }
    sync()
    let latest = store.getState().latest?.bar
    return store.subscribe((state) => {
      if (state.latest?.bar === latest) return
      latest = state.latest?.bar
      sync()
    })
  }, [primitive, drawing, controller, store])

  // A click on a count, a pill, the invalidation line or a target band selects that count.
  useEffect(() => {
    const onClick = (param: Parameters<Parameters<typeof chart.subscribeClick>[0]>[0]) => {
      const hit = parseObjectId(
        param.hoveredInfo?.objectId ?? param.hoveredObjectId ?? store.getState().hovered?.id,
      )
      if (hit) useUi.getState().select({ kind: 'scenario', id: hit.scenarioId })
    }
    chart.subscribeClick(onClick)
    return () => chart.unsubscribeClick(onClick)
  }, [chart, store])

  usePriceTags('scenarios', drawing.tags)
  useReadoutSlot('invalidation', () =>
    highlighted && hasLevel(highlighted.invalidation.price)
      ? { price: highlighted.invalidation.price, label: 'Inv' }
      : null,
  )
  useReadoutSlot('target', (ref) => (highlighted ? nearestTarget(highlighted, ref) : null))
  useSummaryLine('scenarios', summarySentence(highlighted, total ?? shown.length, decimals))

  return (
    <>
      <ZoneOverlay zones={drawing.zones} />
      <ScenarioHoverCard shown={shown} />
    </>
  )
}
