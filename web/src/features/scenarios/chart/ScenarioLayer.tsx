import { useEffect, useMemo } from 'react'

import { CLICK_ORDER, nearest, useClickTarget, type TouchHit } from '@/features/chart/clickTarget'
import { ZoneOverlay } from '@/features/chart/overlays/ZoneOverlay'
import { ZonePrimitive } from '@/features/chart/overlays/ZonePrimitive'
import {
  useLevels,
  useReadoutSlot,
  useSeriesPrimitive,
  useChart,
  useSpots,
  useSummaryLine,
} from '@/features/chart/overlays/hooks'
import { useMarks, type MarkSource } from '@/features/chart/overlays/marks'
import {
  buildDrawing,
  describeObject,
  invalidationSide,
  liveEnds,
  MAX_TARGETS,
  nearestTarget,
  parseObjectId,
  summarySentence,
  targetEdge,
} from '@/features/scenarios/chart/drawing'
import { useReachedTargets } from '@/features/scenarios/chart/useReachedTargets'
import { countSpots } from '@/features/scenarios/chart/spots'
import { useWholeCount } from '@/features/scenarios/chart/wholeCount'
import { hasLevel } from '@/features/scenarios/format'
import { passedWarning } from '@/features/scenarios/plain'
import { targetsName } from '@/features/chart/bar/levels'
import { useClosedClose } from '@/features/chart/useClosedClose'
import { invalidLabel, type TermKey } from '@/features/help/terms'
import type { Logical } from 'lightweight-charts'
import { WavePrimitive } from '@/features/scenarios/chart/WavePrimitive'
import type { Scenario } from '@/lib/contract'
import { useUi } from '@/stores/ui'

interface ScenarioLayerProps {
  /** The counts to draw: the top five, and the highlighted one when it ranks lower. */
  shown: readonly Scenario[]
  highlighted: Scenario | null
  /** How many counts are stored for the timeframe (for "count 3 of 8"); defaults to `shown`. */
  total?: number
  /** Leaves out the targets price has been at. */
  hidePassed?: boolean
}

/** Whose explanation the card of a part shows. */
const termOf = (part: string): TermKey =>
  part === 'line'
    ? 'wave-count'
    : part === 'inv'
      ? 'invalid'
      : part[0] === 'w'
        ? 'wave-number'
        : 'target'

/**
 * The wave counts as a chart overlay (#21): lines, wave numbers, the invalidation level, target
 * bands, readout levels, the screen-reader sentence and click and hover handling. Render it as a
 * child of the chart (ChartView's `overlays`).
 */
export function ScenarioLayer({ shown, highlighted, total, hidePassed }: ScenarioLayerProps) {
  const { controller, store, decimals } = useChart()
  // Asked for as a whole, every wave of the count has to be named, and every target drawn.
  const id = highlighted?.scenario_id
  const whole = useWholeCount((s) => s.done && s.request?.scenario.scenario_id === id)
  const hide = hidePassed && !whole
  const passed = useReachedTargets(hide ? highlighted : null)
  const drawing = useMemo(
    () => buildDrawing(shown, highlighted, passed, hide),
    [shown, highlighted, passed, hide],
  )
  const primitive = useSeriesPrimitive(
    useMemo(
      () => new WavePrimitive({ timeToLogical: (t) => controller.timeToLogical(t) }),
      [controller],
    ),
  )

  useEffect(() => {
    primitive.setDrawing(drawing)
  }, [primitive, drawing])

  // The live end of the wave in progress follows the newest bar.
  useEffect(() => {
    const sync = () => {
      primitive.setLiveEnds(liveEnds(drawing, (t, side) => controller.extremeSince(t, side)))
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
  const zones = useMemo(() => new ZonePrimitive(), [])
  useClickTarget({
    order: CLICK_ORDER.scenarios,
    touchHit: (x, y, reach) =>
      nearest([
        controller.labels.hitTest(x, y, 'scenarios', reach),
        primitive.hitTest(x, y, reach) as TouchHit | null,
        zones.hitTest(x, y, reach) as TouchHit | null,
      ]),
    onClick: (id) => {
      const hit = parseObjectId(id)
      if (hit) useUi.getState().select({ kind: 'scenario', id: hit.scenarioId })
    },
  })

  // The label layout asks for the places whenever the view changes.
  const spots = useMemo(
    () =>
      countSpots(
        drawing,
        {
          at: (time, price) => {
            const logical = controller.timeToLogical(time)
            const x = logical === null ? null : controller.logicalToX(logical as Logical)
            const y = controller.candles.priceToCoordinate(price)
            const { width, height } = controller.chart.paneSize(0)
            return x === null || y === null || x < 0 || x > width || y < 0 || y > height
              ? null
              : { x, y }
          },
          end: (id) => primitive.liveEnd(id),
        },
        whole,
      ),
    [drawing, controller, primitive, whole],
  )
  useLevels('scenarios', drawing.levels)
  useSpots('scenarios', spots)

  const source = useMemo<MarkSource>(
    () => ({
      group: 'Wave count',
      opens: () => true,
      card: (id) => {
        const hit = parseObjectId(id)
        const card = hit && describeObject(id, shown, decimals, controller.lastClose)
        if (!hit || !card) return null
        const [name, ...lines] = card
        return { name: name!, term: termOf(hit.part), lines }
      },
      list: () => [
        ...drawing.levels,
        ...drawing.counts.flatMap((c) =>
          c.highlighted
            ? c.points.map((p) => ({ id: p.id, price: p.price }))
            : [{ id: `scn|${c.id}|line`, price: c.points.at(-1)?.price ?? null }],
        ),
      ],
      select: (id) => {
        const hit = parseObjectId(id)
        if (hit) useUi.getState().select({ kind: 'scenario', id: hit.scenarioId })
      },
    }),
    [drawing, shown, decimals, controller],
  )
  useMarks('scenarios', source)

  const last = useClosedClose()
  const broken = highlighted !== null && passedWarning(highlighted, last) !== null
  useReadoutSlot(
    'invalidation',
    () =>
      highlighted && hasLevel(highlighted.invalidation.price)
        ? {
            price: highlighted.invalidation.price,
            label: invalidLabel(invalidationSide(highlighted)),
            ...(broken ? { note: 'already reached', warn: true } : {}),
          }
        : null,
    `${id}|${broken}`,
  )
  const reached = useReachedTargets(highlighted)
  useReadoutSlot(
    'target',
    (ref) => {
      if (!highlighted) return null
      const count = Math.min(highlighted.targets.length, MAX_TARGETS)
      if (count > 0 && reached.size === count) {
        const price = targetEdge(highlighted, count - 1)
        return { price, text: `${targetsName(count)} already reached` }
      }
      return nearestTarget(highlighted, ref, reached)
    },
    `${id}|${[...reached].join()}`,
  )
  useSummaryLine('scenarios', summarySentence(highlighted, total ?? shown.length, decimals))

  return <ZoneOverlay zones={drawing.zones} primitive={zones} />
}
