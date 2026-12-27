import { describe, expect, it } from 'vitest'

import { boxId, cancelId, pillId, roadDrawing } from '@/features/roadmap/chart/drawing'
import { seconds } from '@/features/roadmap/chart/layout'
import { roadCard, roadLevels, roadSpots, type Where } from '@/features/roadmap/chart/marks'
import type { RoadMap } from '@/lib/roadMaps'
import { LAST_CLOSE, roadMaps } from '@/test/roadMapFixtures'

const last = { time: seconds('2026-12-21T00:00:00Z'), price: LAST_CLOSE }
const DAY = 86_400

/** 1000 × 500, `days` from the last bar onwards and prices from `min` to `max`. */
function named(map: RoadMap, { days = 2000, min = 0, max = 200_000 } = {}) {
  const where: Where = {
    x: (t) => ((t - last.time) / DAY / days) * 1000,
    y: (p) => 500 * (1 - (p - min) / (max - min)),
    size: () => ({ width: 1000, height: 500 }),
  }
  const drawing = roadDrawing(map, last, false)
  return { drawing, spots: roadSpots(map, drawing, where), levels: roadLevels(map, drawing) }
}
const pointer = (map: RoadMap, view: Parameters<typeof named>[1]) =>
  named(map, view).spots.find((s) => s.id === pillId(map.id))

describe('a road map’s names', () => {
  it('names every stage with its zone, and alone by number where room is short', () => {
    const { spots } = named(roadMaps.waiting)
    const first = spots.find((s) => s.id === boxId(1, 1))!
    expect(first.text).toMatch(/^Stage 1: [\d,.]+–[\d,.]+$/)
    expect(first.short).toBe('Stage 1')
  })

  it.each([
    ['below', { min: 40_000, max: 60_000 }, 'bottom'],
    ['above', { min: 0, max: 20_000 }, 'top'],
    ['right of', { days: 5 }, 'middle'],
  ] as const)('points to the active zone %s the view', (_, view, at) => {
    const spot = pointer(roadMaps.waiting, view)!
    const [place] = spot.places(120, 18)
    expect(spot.short).toBe('Stage 1 off screen')
    expect(place!.x).toBe(1000 - 120 - 8)
    if (at === 'top') expect(place!.y).toBe(8)
    if (at === 'bottom') expect(place!.y).toBeGreaterThan(400)
  })

  it('points to nothing while the zone is in view, or on a cancelled map', () => {
    expect(pointer(roadMaps.waiting, {})!.places(120, 18)).toEqual([])
    expect(pointer(roadMaps.cancelled, { min: 40_000, max: 60_000 })).toBeUndefined()
  })

  it('names the levels that cancel it, with their price in the card', () => {
    const { drawing, levels } = named(roadMaps.cancelled)
    const side = roadMaps.cancelled.cancelled!.side
    expect(levels.map((l) => [l.text, l.short, l.kind])).toEqual([
      [`Road map cancelled ${side}`, `Cancelled ${side}`, 'roadmap'],
    ])
    const card = roadCard(roadMaps.cancelled, drawing, cancelId(roadMaps.cancelled.id, side))!
    expect(card.lines[0]).toMatch(/^Level [\d,.]+$/)
    expect(roadCard(roadMaps.cancelled, drawing, 'plan:1:stop')).toBeNull()
  })
})
