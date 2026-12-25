/** What the primitive draws for one road map, in times and prices. Pure. */
import {
  currentNumber,
  pathPoints,
  priceRange,
  stageBoxes,
  type PathPoint,
  type RoadPath,
  type StageBox,
} from '@/features/roadmap/chart/layout'
import {
  arrow,
  priceText,
  shortPrice,
  stateText,
  windowText,
  zoneText,
} from '@/features/roadmap/text'
import type { RoadMap } from '@/lib/roadMaps'

export interface DrawnStage extends StageBox {
  /** "1 ↓ 31,000–33,000", and with short prices for a narrow pane. */
  label: string
  short: string
  window: string | null
}

export interface RoadDrawing {
  id: number
  stages: DrawnStage[]
  path: RoadPath
  /** The levels that would cancel the map, or the one that did. */
  cancels: { price: number; label: string }[]
  /** The price range to scale to while the whole map is shown; null: leave the scale alone. */
  autoscale: { min: number; max: number } | null
}

function cancelLines(map: RoadMap): RoadDrawing['cancels'] {
  const line = (price: number, side: 'above' | 'below') => ({
    price,
    label: `Cancelled ${side} ${priceText(price)}`,
  })
  if (map.cancelled) return [line(map.cancelled.price, map.cancelled.side)]
  const above = map.active?.cancel_above
  const below = map.active?.cancel_below
  return [
    ...(above ? [line(above.price, 'above')] : []),
    ...(below ? [line(below.price, 'below')] : []),
  ]
}

export function roadDrawing(map: RoadMap, last: PathPoint, whole: boolean): RoadDrawing {
  const stages = stageBoxes(map, last.time).map((box, i) => {
    const stage = map.stages[i]!
    const head = `${box.number} ${arrow(box.direction)}`
    return {
      ...box,
      label: `${head} ${zoneText(stage)}`,
      short: `${head} ${zoneText(stage, shortPrice)}`,
      window: windowText(stage.window_from, stage.window_to),
    }
  })
  return {
    id: map.id,
    stages,
    path: pathPoints(map, last),
    cancels: cancelLines(map),
    autoscale: whole ? priceRange(map.stages) : null,
  }
}

export const boxId = (mapId: number, stage: number) => `roadmap:${mapId}:${stage}`
export const pillId = (mapId: number) => `roadmap:${mapId}:fit`

export function parseRoadHit(id: string): { mapId: number; part: number | 'fit' } | null {
  const found = /^roadmap:(\d+):(\d+|fit)$/.exec(id)
  if (!found) return null
  return { mapId: Number(found[1]), part: found[2] === 'fit' ? 'fit' : Number(found[2]) }
}

export function roadSummary(map: RoadMap): string {
  const current = currentNumber(map)
  const stage = current === null ? null : map.stages[current - 1]!
  const where = stage ? `, ${stage.direction} to ${zoneText(stage)}` : ''
  return `Road map ${map.name}: ${stateText(map)}${where}.`
}
