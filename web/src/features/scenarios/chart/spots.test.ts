import { describe, expect, it } from 'vitest'

import { buildDrawing } from '@/features/scenarios/chart/drawing'
import { countSpots, type Where } from '@/features/scenarios/chart/spots'
import { fixtureBars } from '@/test/candles'
import { fixtureScenarios } from '@/test/scenarioFixtures'

const top5 = fixtureScenarios({ bars: fixtureBars({ count: 300, tf: '1d' }), tf: '1d' }).slice(0, 5)
const drawing = buildDrawing(top5, top5[0]!)
const here: Where = { at: () => ({ x: 100, y: 100 }), end: () => undefined }

describe('countSpots', () => {
  const spots = countSpots(drawing, here)
  const pills = spots.filter((s) => s.look === 'pill' || s.look === 'hollow')
  const others = spots.filter((s) => s.look === 'outline')

  it('asks for the wave numbers of the highlighted count, newest first', () => {
    const count = drawing.counts.at(-1)!
    expect(pills.map((p) => p.id)).toEqual(count.points.map((p) => p.id).reverse())
    expect(pills.map((p) => p.text)).toEqual(count.points.map((p) => p.label).reverse())
    const side = count.points.at(-1)!.side
    const [first] = pills[0]!.places(20, 18)
    expect(first).toEqual({ x: 90, y: side === 'above' ? 76 : 106 })
  })

  it('names every other count by its rank, never by a bare digit', () => {
    expect(others.map((s) => s.text).sort()).toEqual(['Count 2', 'Count 3', 'Count 4', 'Count 5'])
    expect(others.every((s) => s.mergeKey === 'count-end')).toBe(true)
    expect(others[0]!.merge!([others[2]!, others[0]!])).toEqual({
      text: `Counts 2, 4 also end here`,
      short: 'Counts 2, 4',
    })
  })

  it('says a run of ranks as a range', () => {
    expect(others[0]!.merge!(others)).toEqual({
      text: 'Counts 2 to 5 also end here',
      short: 'Counts 2 to 5',
    })
  })

  it('asks for nothing where the point is off the pane', () => {
    const off = countSpots(drawing, { ...here, at: () => null })
    expect(off.every((s) => s.places(20, 18).length === 0)).toBe(true)
  })
})
