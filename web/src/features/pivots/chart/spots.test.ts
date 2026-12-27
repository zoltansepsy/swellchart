import type { UTCTimestamp } from 'lightweight-charts'
import { describe, expect, it } from 'vitest'

import type { PivotMark } from '@/features/pivots/chart/model'
import { pivotCard, pivotId, pivotSpots } from '@/features/pivots/chart/spots'

const mark = (time: number, kind: 'H' | 'L', provisional = false): PivotMark => ({
  time: time as UTCTimestamp,
  price: 100,
  kind,
  provisional,
})

describe('swing point names', () => {
  it('stand above a high and below a low, the newest ranked first', () => {
    const [high, low] = pivotSpots([mark(10, 'H'), mark(20, 'L')], {
      x: (t) => t,
      y: () => 50,
    })
    expect([high!.text, low!.text]).toEqual(['High', 'Low'])
    expect(high!.places(30, 18)).toEqual([{ x: -5, y: 27 }])
    expect(low!.places(30, 18)).toEqual([{ x: 5, y: 55 }])
    expect(low!.rank).toBeLessThan(high!.rank)
  })

  it('have a card with price, date and whether it can still move', () => {
    const marks = [mark(1_800_000_000, 'L', true)]
    const card = pivotCard(marks, pivotId(marks[0]!), 2)!
    expect(card.name).toBe('Swing low')
    expect(card.lines).toEqual([expect.stringContaining('100.00 on '), expect.any(String)])
    expect(pivotCard(marks, 'gap:1', 2)).toBeNull()
  })
})
