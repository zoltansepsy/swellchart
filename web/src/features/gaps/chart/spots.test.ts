import type { UTCTimestamp } from 'lightweight-charts'
import { describe, expect, it } from 'vitest'

import type { Band } from '@/features/gaps/chart/model'
import { gapSpots, type Naming, type Where } from '@/features/gaps/chart/spots'

const band = (over: Partial<Band> = {}): Band => ({
  id: 'gap:1',
  gapId: 1,
  from: 100 as UTCTimestamp,
  to: null,
  low: 100,
  high: 160,
  target: 100,
  fillPct: 0,
  direction: 'up',
  status: 'open',
  style: 'open',
  label: 'full',
  shortLabel: 'short',
  approximate: false,
  ...over,
})

/** x is the time, y is 600 − the price. */
const where: Where = {
  x: (time) => time,
  y: (price) => 600 - price,
  spacing: () => 10,
  newest: () => 760,
  size: () => ({ width: 800, height: 600 }),
}
const naming: Naming = { tone: 'gap-cme', minSpacing: 0, selected: null, price: 100 }

describe('gapSpots', () => {
  it('starts a name inside the band at the edge the price has to reach', () => {
    const [spot] = gapSpots([band()], naming, where)
    expect(spot!.places(80, 18)[0]).toEqual({ x: 106, y: 481 })
    const [down] = gapSpots([band({ target: 160 })], naming, where)
    expect(down!.places(80, 18)[0]).toEqual({ x: 106, y: 441 })
  })

  it('never pins a name to the right edge, and none where the edge is out of view', () => {
    const [spot] = gapSpots([band({ from: 760 as UTCTimestamp })], naming, where)
    expect(spot!.places(80, 18).every((p) => p.x !== 800 - 80 - 6)).toBe(true)
    const [above] = gapSpots([band({ target: 900, high: 900 })], naming, where)
    expect(above!.places(80, 18)).toEqual([])
  })

  it('names the nearest open gap first and a filled one only when it is chosen', () => {
    const bands = [
      band({ id: 'gap:1', target: 300 }),
      band({ id: 'gap:2', target: 110 }),
      band({ id: 'gap:3', style: 'filled', status: 'filled' }),
    ]
    const names = gapSpots(bands, naming, where)
    expect(names.map((s) => s.id)).toEqual(['gap:2', 'gap:1'])
    expect(names[0]!.rank).toBeLessThan(names[1]!.rank)
    const chosen = gapSpots(bands, { ...naming, selected: 'gap:3' }, where)
    expect(chosen.map((s) => s.id)).toContain('gap:3')
  })

  it('leaves fair value gaps unnamed when zoomed out, except the chosen one', () => {
    const fvg: Naming = { ...naming, tone: 'gap-fvg', minSpacing: 20 }
    const [spot] = gapSpots([band({ id: 'fvg:1' })], fvg, where)
    expect(spot).toMatchObject({ look: 'faded' })
    expect(spot!.places(80, 18)).toEqual([])
    const [chosen] = gapSpots([band({ id: 'fvg:1' })], { ...fvg, selected: 'fvg:1' }, where)
    expect(chosen!.places(80, 18)).not.toEqual([])
  })
})
