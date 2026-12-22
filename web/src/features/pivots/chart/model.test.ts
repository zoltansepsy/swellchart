import { describe, expect, it } from 'vitest'

import { pivotMarks, pivotSummary } from '@/features/pivots/chart/model'
import type { PivotLevel } from '@/lib/pivots'

const level: PivotLevel = {
  sensitivity: 'medium',
  threshold: '4atr',
  degree: 'Minor',
  scale: 'log',
  last_bar: '2026-12-20T00:00:00Z',
  has_more: false,
  pivots: [
    {
      ts: '2026-12-10T00:00:00Z',
      price: 94_000,
      kind: 'L',
      confirmed_at: '2026-12-11T00:00:00Z',
      provisional: false,
    },
    {
      ts: '2026-12-18T00:00:00Z',
      price: 98_250,
      kind: 'H',
      confirmed_at: '2026-12-19T00:00:00Z',
      provisional: false,
    },
    { ts: '2026-12-20T00:00:00Z', price: 96_100, kind: 'L', confirmed_at: null, provisional: true },
  ],
}

describe('pivotMarks', () => {
  it('keeps the order and the provisional flag, with times in seconds', () => {
    expect(pivotMarks(level).map((m) => [m.time, m.kind, m.provisional])).toEqual([
      [Date.parse('2026-12-10T00:00:00Z') / 1000, 'L', false],
      [Date.parse('2026-12-18T00:00:00Z') / 1000, 'H', false],
      [Date.parse('2026-12-20T00:00:00Z') / 1000, 'L', true],
    ])
    expect(pivotMarks(undefined)).toEqual([])
  })
})

describe('pivotSummary', () => {
  it('names the last confirmed pivot and the provisional one', () => {
    expect(pivotSummary(level, 2)).toBe(
      'Swing pivots, medium (4atr): 2 shown, last a high at 98,250.00 on 18 Dec; provisional low at 96,100.00.',
    )
  })

  it('is null without pivots', () => {
    expect(pivotSummary(undefined, 2)).toBeNull()
    expect(pivotSummary({ ...level, pivots: [] }, 2)).toBeNull()
  })
})
