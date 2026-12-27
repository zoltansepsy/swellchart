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
import { label as termLabel } from '@/features/help/terms'
import { headingText, stateText, windowText, zoneText } from '@/features/roadmap/text'
import type { RoadMap } from '@/lib/roadMaps'

export interface DrawnStage extends StageBox {
  /** "Stage 1: 31,000–33,000", and its number alone for a narrow pane. */
  label: string
  short: string
  window: string | null
}

export interface RoadDrawing {
  id: number
  stages: DrawnStage[]
  path: RoadPath
  /** The levels that would cancel the map, or the one that did. */
  cancels: { price: number; side: 'above' | 'below' }[]
  /** The price range to scale to while the whole map is shown; null: leave the scale alone. */
  autoscale: { min: number; max: number } | null
}

function cancelLines(map: RoadMap): RoadDrawing['cancels'] {
  if (map.cancelled) return [{ price: map.cancelled.price, side: map.cancelled.side }]
  const above = map.active?.cancel_above
  const below = map.active?.cancel_below
  return [
    ...(above ? [{ price: above.price, side: 'above' as const }] : []),
    ...(below ? [{ price: below.price, side: 'below' as const }] : []),
  ]
}

export function roadDrawing(map: RoadMap, last: PathPoint, whole: boolean): RoadDrawing {
  const stages = stageBoxes(map, last.time).map((box, i) => {
    const stage = map.stages[i]!
    const name = `${termLabel('stage')} ${box.number}`
    return {
      ...box,
      label: `${name}: ${zoneText(stage)}`,
      short: name,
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
  const where = stage ? `, ${headingText(stage)}` : ''
  return `Road map ${map.name}: ${stateText(map)}${where}.`
}

export const cancelId = (mapId: number, side: 'above' | 'below') => `roadmap:${mapId}:${side}`
