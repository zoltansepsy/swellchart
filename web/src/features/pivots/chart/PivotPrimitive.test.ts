import type { UTCTimestamp } from 'lightweight-charts'
import { describe, expect, it } from 'vitest'

import { fakeChart } from '@/features/gaps/chart/fakes'
import type { PivotMark } from '@/features/pivots/chart/model'
import { PivotPrimitive } from '@/features/pivots/chart/PivotPrimitive'

const mark = (hour: number, kind: 'H' | 'L' = 'H', provisional = false): PivotMark => ({
  time: (hour * 3600) as UTCTimestamp,
  price: 100 + hour,
  kind,
  provisional,
})

const count = (p: PivotPrimitive) => (p as unknown as { count: number }).count

describe('PivotPrimitive', () => {
  it('does not redraw for equal marks', () => {
    const f = fakeChart()
    const p = new PivotPrimitive()
    p.attached(f.param)
    p.setMarks([mark(10)])
    p.setMarks([mark(10)])
    expect(f.requestUpdate).toHaveBeenCalledTimes(1)
  })

  it('skips marks before the first loaded bar', () => {
    const f = fakeChart({
      times: Array.from({ length: 100 }, (_, i) => (i + 20) * 3600),
      range: { from: 0, to: 100 },
    })
    const p = new PivotPrimitive()
    p.attached(f.param)
    p.setMarks([mark(5), mark(30, 'L'), mark(40)])
    p.updateAllViews()
    expect(count(p)).toBe(2)
  })

  it('draws only the marks in view, plus one on each side', () => {
    const marks = Array.from({ length: 50 }, (_, i) => mark(i * 2, i % 2 ? 'L' : 'H'))
    const f = fakeChart({ range: { from: 40, to: 60 } })
    const p = new PivotPrimitive()
    p.attached(f.param)
    p.setMarks(marks)
    p.updateAllViews()
    // Marks at bars 40..60 in steps of 2: 11, plus one either side.
    expect(count(p)).toBe(13)
  })

  it('draws nothing without marks', () => {
    const f = fakeChart()
    const p = new PivotPrimitive()
    p.attached(f.param)
    p.updateAllViews()
    expect(count(p)).toBe(0)
  })
})
