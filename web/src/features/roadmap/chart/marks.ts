/** A road map's names, levels and cards, for the label layout. Pure. */
import type { LevelLabel, Point, SpotLabel } from '@/features/chart/overlays/labels/types'
import type { MarkCard } from '@/features/chart/overlays/marks'
import { label } from '@/features/help/terms'
import { boxId, cancelId, pillId, type RoadDrawing } from '@/features/roadmap/chart/drawing'
import { headingText, priceText, shortPrice, zoneText } from '@/features/roadmap/text'
import type { RoadMap } from '@/lib/roadMaps'

/** `from`: the newest bar's logical index, where the lines begin. */
export function roadLevels(map: RoadMap, drawing: RoadDrawing, from?: number): LevelLabel[] {
  return drawing.cancels.map((cancel) => ({
    id: cancelId(map.id, cancel.side),
    kind: 'roadmap',
    price: cancel.price,
    text: `${label('road-map')} cancelled ${cancel.side}`,
    short: `Cancelled ${cancel.side}`,
    tone: 'invalidation',
    rank: 11,
    group: `roadmap:${map.id}`,
    line: 'dashed',
    from,
  }))
}

export interface Where {
  x: (time: number) => number | null
  y: (price: number) => number | null
  size: () => { width: number; height: number }
}

/**
 * The stages' names, at their boxes, and the name that points to the active stage while it is out
 * of view (a click on it shows the whole map).
 */
export function roadSpots(map: RoadMap, drawing: RoadDrawing, where: Where): SpotLabel[] {
  /** A stage's box in pane pixels; null when it cannot be placed. */
  const box = (i: number) => {
    const stage = drawing.stages[i]!
    const { width, height } = where.size()
    const x1 = where.x(stage.from)
    const x2 = stage.to === null ? width : where.x(stage.to)
    const y1 = stage.high === null ? 0 : where.y(stage.high)
    const y2 = stage.low === null ? height : where.y(stage.low)
    if (x1 === null || x2 === null || y1 === null || y2 === null) return null
    return { x1, x2, y1, y2, width, height }
  }
  const spots: SpotLabel[] = drawing.stages.map((stage, i) => ({
    id: boxId(map.id, stage.number),
    text: stage.label,
    short: stage.short,
    tone: stage.direction === 'up' ? 'bull' : 'bear',
    rank: stage.state === 'active' ? 11 : 13 + stage.number / 100,
    places: (w, h): Point[] => {
      const b = box(i)
      if (!b || b.x2 < 0 || b.x1 > b.width || b.y2 < 0 || b.y1 > b.height) return []
      const x = Math.max(2, Math.min(b.x1 + 2, b.width - w - 2))
      return [
        { x, y: Math.max(2, b.y1 + 2) },
        { x, y: b.y1 - h - 2 },
        { x, y: b.y2 + 2 },
      ]
    },
  }))
  const active = drawing.stages.findIndex((s) => s.state === 'active')
  const stage = drawing.stages[active]
  if (stage) {
    const zone = map.stages[active]!
    const away = () => {
      const b = box(active)
      if (!b) return null
      const arrow = b.y2 < 0 ? '↑' : b.y1 > b.height ? '↓' : b.x1 > b.width ? '→' : null
      return arrow && { ...b, arrow }
    }
    spots.push({
      id: pillId(map.id),
      // No arrow in the text, which stays while the view moves: the place shows the way.
      text: `${stage.short} off screen: ${zoneText(zone, shortPrice)}`,
      short: `${stage.short} off screen`,
      tone: 'accent',
      look: 'outline',
      rank: 11,
      places: (w, h) => {
        const now = away()
        if (!now) return []
        const { width, height } = now
        const y = now.arrow === '↑' ? 8 : now.arrow === '↓' ? height - h - 40 : Math.max(8, now.y1)
        const row = Math.min(y, height - h - 40)
        // Rows above and below, so that candles in one do not lose where the zone lies.
        return [row, row + h + 4, row - h - 4, row - 2 * (h + 4), row - 3 * (h + 4)].flatMap((at) =>
          [width - w - 8, width / 2 - w / 2, 8].map((x) => ({ x, y: at })),
        )
      },
    })
  }
  return spots
}

export function roadCard(map: RoadMap, drawing: RoadDrawing, id: string): MarkCard | null {
  const cancel = drawing.cancels.find((c) => cancelId(map.id, c.side) === id)
  if (cancel) {
    return {
      name: `${label('road-map')} cancelled ${cancel.side}`,
      term: 'road-map-cancel',
      lines: [`Level ${priceText(cancel.price)}`, map.name],
    }
  }
  const stage = drawing.stages.find(
    (s) => boxId(map.id, s.number) === id || (s.state === 'active' && pillId(map.id) === id),
  )
  if (!stage) return null
  return {
    name: `${label('stage')} ${stage.number}`,
    term: 'stage',
    lines: [
      headingText(map.stages[stage.number - 1]!),
      ...(stage.window ? [stage.window] : []),
      map.name,
    ],
  }
}
