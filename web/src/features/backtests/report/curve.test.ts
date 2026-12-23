import { describe, expect, it } from 'vitest'

import {
  buildCurve,
  byYear,
  curveSentence,
  missingBands,
  nearest,
  summary,
  thinOut,
} from '@/features/backtests/report/curve'
import type { CurveTrades } from '@/lib/backtests'

const at = (day: string) => Date.parse(day) / 1000
const trades: CurveTrades = {
  exit_at: [at('2024-01-05'), at('2024-02-05'), at('2025-03-05'), at('2025-04-05')],
  r: [2, -1, -1, 3],
  setup_type: ['wave_3', 'wave_5', 'wave_3', 'wave_3'],
  timeframe: ['1h', '4h', '1h', '4h'],
  proxy: [true, false, false, false],
}
const ALL = { setup: 'all', timeframe: 'all' } as const

describe('the R curve', () => {
  it('runs a total over the trades that pass the filter', () => {
    expect(buildCurve(trades, ALL).map((p) => p.total)).toEqual([2, 1, 0, 3])
    expect(buildCurve(trades, { setup: 'wave_3', timeframe: '1h' }).map((p) => p.total)).toEqual([
      2, 1,
    ])
  })

  it('finds the worst drop and what each year made', () => {
    const points = buildCurve(trades, ALL)
    expect(summary(points)).toEqual({
      n: 4,
      total: 3,
      drop: 2,
      dropFrom: Date.parse('2024-01-05'),
      dropTo: Date.parse('2025-03-05'),
    })
    expect(byYear(points)).toEqual([
      { year: 2024, closed: 2, r: 1, total: 1 },
      { year: 2025, closed: 2, r: 2, total: 3 },
    ])
    expect(curveSentence(points)).toContain('4 closed trades: ends at +3.00R, worst drop 2.00R')
    expect(summary([])).toMatchObject({ n: 0, total: 0, drop: 0 })
  })

  it('keeps the extremes of a column when thinning', () => {
    const many = buildCurve(
      {
        exit_at: [1, 2, 3, 4, 5],
        r: [1, 4, -8, 2, 1],
        setup_type: Array(5).fill('wave_3'),
        timeframe: Array(5).fill('1h'),
        proxy: Array(5).fill(false),
      },
      ALL,
    )
    expect(thinOut(many, () => 0).map((p) => p.total)).toEqual([1, 5, -3, 0])
  })

  it('finds the nearest trade and joins months without data', () => {
    const points = buildCurve(trades, ALL)
    expect(nearest(points, Date.parse('2024-01-25'))?.n).toBe(2)
    expect(nearest([], 0)).toBeNull()
    expect(missingBands(['2019-06', '2019-05', '2019-09'])).toEqual([
      { from: Date.UTC(2019, 4, 1), to: Date.UTC(2019, 6, 1) },
      { from: Date.UTC(2019, 8, 1), to: Date.UTC(2019, 9, 1) },
    ])
  })
})
