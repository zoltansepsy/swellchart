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
  fixtureArmedThrustPlan,
  fixtureClosedPlan,
  fixturePlan,
  fixtureShortPlan,
  fixtureTakenPlan,
  fixtureThrustPlan,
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

  it('names entry, stop, liquidation and every target at its near edge', () => {
    const levels = planDrawing(plan, 'spot').levels
    expect(levels.map((l) => [l.id, l.text, l.rank, l.keep])).toEqual([
      ['plan:101:entry', '≈ Plan entry', 7, false],
      ['plan:101:stop', '≈ Plan stop', 6, true],
      ['plan:101:liq', '≈ Plan liquidation', 8, false],
      ['plan:101:t1', expect.stringMatching(/^≈ Plan target 1, \d\.\dR$/), 9, false],
      ['plan:101:t2', expect.stringMatching(/^≈ Plan target 2, \d\.\dR$/), 9, false],
      ['plan:101:t3', expect.stringMatching(/^≈ Plan target 3, \d\.\dR$/), 9, false],
    ])
    expect(levels[3]!.short).toBe('≈ Plan target 1')
    const perp = planDrawing(plan, 'perp').levels
    expect(perp.map((l) => l.text).slice(0, 3)).toEqual([
      'Plan entry',
      'Plan stop',
      '≈ Plan liquidation',
    ])
    expect(perp[3]!.price).toBe(101_200)
    expect(planDrawing(fixtureShortPlan(), 'perp').levels[3]!.price).toBe(94_300)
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

describe('a moving entry', () => {
  const thrust = fixtureThrustPlan()

  it('is drawn along every level, with a guide from B and D', () => {
    const drawn = planDrawing(thrust, 'perp')
    const path = drawn.lines[0]!.path!
    expect(path).toHaveLength(20)
    expect(path[0]).toEqual({ time: s('2026-12-21T13:00:00Z'), price: 97_480 })
    expect(path.at(-1)!.price).toBe(96_720)
    expect(drawn.lines[0]!.price).toBe(97_400)
    expect(drawn.guide!.map((p) => p.price)).toEqual([99_560, 97_960, 97_480])
    expect(drawn.autoscale!.max).toBe(102_000)
    expect(drawn.autoscale!.min).toBe(95_900)
  })

  it('uses the spot equivalents on the spot chart', () => {
    const drawn = planDrawing(thrust, 'spot')
    expect(drawn.lines[0]!.path![0]!.price).toBe(97_412.35)
    expect(drawn.guide![0]!.price).toBe(99_492.35)
  })

  it('stops at the bar that reached it', () => {
    const path = planDrawing(fixtureArmedThrustPlan(), 'perp').lines[0]!.path!
    expect(path.map((p) => p.price)).toEqual([97_480, 97_440])
  })

  it('keeps a taken or closed plan’s path at the bar the API kept', () => {
    const { entry } = fixtureArmedThrustPlan()
    for (const status of ['taken', 'closed'] as const) {
      // Later status changes move status_changed_at, never the line's bar.
      const plan = fixtureThrustPlan({ status, entry, status_changed_at: '2026-12-21T22:00:00Z' })
      const path = planDrawing(plan, 'perp').lines[0]!.path!
      expect(path.map((p) => p.price)).toEqual([97_480, 97_440])
    }
  })

  it('has no path or guide for a fixed entry', () => {
    const drawn = planDrawing(plan, 'perp')
    expect(drawn.lines[0]!.path).toBeUndefined()
    expect(drawn.guide).toBeNull()
  })

  it('is said to move, in the summary and on hover', () => {
    expect(planSummary(thrust, 'perp', 1)).toContain(
      'entry 97,400.0, moving with the B–D line, stop 95,900.0, first target 102,000.0, ',
    )
    const lines = describePlanHit(thrust, 'perp', 'entry', null, 1)
    expect(lines).toContain('This is the price for the current bar')
    expect(describePlanHit(thrust, 'perp', 't1', null, 1)[1]).toBe('102,000.0 (≈ 101,932.4 spot)')
    expect(describePlanHit(fixtureArmedThrustPlan(), 'perp', 'entry', null, 1)).not.toContain(
      'This is the price for the current bar',
    )
  })
})
