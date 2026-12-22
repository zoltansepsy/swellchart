import { describe, expect, it } from 'vitest'

import {
  describePlanHit,
  parsePlanHit,
  planDrawing,
  planEnd,
  planSummary,
  seriesFor,
} from '@/features/plans/chart/drawing'
import {
  fixtureClosedPlan,
  fixturePlan,
  fixtureShortPlan,
  fixtureTakenPlan,
} from '@/test/planFixtures'

const s = (iso: string) => Date.parse(iso) / 1000
const plan = fixturePlan()

describe('seriesFor', () => {
  it('draws on the perpetual and the analysed series only', () => {
    expect(seriesFor(plan, 'BTCUSDT@bybit-perp')).toBe('perp')
    expect(seriesFor(plan, 'BTCUSDT@binance-spot')).toBe('spot')
    expect(seriesFor(plan, 'BTC@cme-continuous')).toBeNull()
  })
})

describe('planDrawing', () => {
  it('takes the chart series’ prices', () => {
    const perp = planDrawing(plan, 'perp')
    const spot = planDrawing(plan, 'spot')
    expect(perp.lines.map((l) => [l.kind, l.price])).toEqual([
      ['entry', 96_980],
      ['stop', 94_950],
      ['liq', 65_138.6],
    ])
    expect(spot.lines[0]?.price).toBe(96_912.35)
    expect(spot.lines[2]?.price).toBeCloseTo(65_138.6 - 67.65, 6)
    expect(spot.approximate).toBe(true)
  })

  it('tags entry, stop, the near edge of T1 and the liquidation', () => {
    const tags = planDrawing(plan, 'spot').tags
    expect(tags.map((t) => [t.id, t.label, t.priority])).toEqual([
      ['plan-entry', 'Entry ≈', 10],
      ['plan-stop', 'Stop ≈', 10],
      ['plan-t1', 'T1 ≈', 10],
      ['plan-liq', 'Liq ≈', 10],
    ])
    expect(planDrawing(plan, 'perp').tags[2]?.price).toBe(101_200)
    expect(planDrawing(fixtureShortPlan(), 'perp').tags[2]?.price).toBe(94_300)
  })

  it('fits the entry, stop and first target, not the liquidation or later targets', () => {
    expect(planDrawing(plan, 'perp').autoscale).toEqual({ min: 94_950, max: 101_900 })
  })

  it('ends by status', () => {
    expect(planEnd(plan)).toBe(s('2026-12-22T09:00:00Z'))
    expect(planEnd(fixtureTakenPlan())).toBeNull()
    expect(planEnd(fixtureClosedPlan())).toBe(s('2026-12-21T14:40:00Z'))
    expect(planDrawing(plan, 'perp').from).toBe(s('2026-12-21T13:00:00Z'))
  })
})

describe('hits and text', () => {
  it('parses only plan ids', () => {
    expect(parsePlanHit('plan:101:stop')).toEqual({ planId: 101, part: 'stop' })
    expect(parsePlanHit('gap:1')).toBeNull()
    expect(parsePlanHit(undefined)).toBeNull()
  })

  it('describes a level', () => {
    expect(describePlanHit(plan, 'perp', 'stop', 96_000, 1)).toEqual([
      'Plan #101 · Stop',
      '94,950.0 (≈ 94,882.4 spot)',
      'Invalidation 95,120.0 (start of wave 1) plus a buffer',
      '−1.1% from the last close',
    ])
    expect(describePlanHit(plan, 'spot', 't1', null, 2)[0]).toBe('Plan #101 · Target 1')
  })

  it('summarises for screen readers', () => {
    expect(planSummary(plan, 'perp', 1)).toBe(
      'Trade plan 101 drawn: long, wave 3 after wave 2, entry 96,980.0, stop 94,950.0, first target 101,200.0 to 101,900.0, liquidation about 65,138.6.',
    )
    expect(planSummary(plan, 'spot', 2)).toMatch(/approximate spot equivalents\.$/)
  })
})
