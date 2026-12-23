import { describe, expect, it } from 'vitest'

import { lineView } from '@/features/plans/line'
import { fixtureArmedThrustPlan, fixturePlan, fixtureThrustPlan } from '@/test/planFixtures'

describe('lineView', () => {
  it('gives the first level, the bar shown and the next one of a waiting order', () => {
    const view = lineView(fixtureThrustPlan())!
    expect([view.first.at, view.first.price.perp]).toEqual(['2026-12-21T13:00:00.000Z', 97_480])
    expect(view.at).toBe('2026-12-21T15:00:00Z')
    expect(view.next?.price.perp).toBe(97_360)
    expect(view.moving).toBe(true)
  })

  it('has no next level after the last bar, and does not move once armed', () => {
    const plan = fixtureThrustPlan()
    const line = plan.entry.line!
    const last = { ...line, at: line.levels.at(-1)!.at }
    expect(lineView({ ...plan, entry: { ...plan.entry, line: last } })?.next).toBeNull()
    expect(lineView(fixtureArmedThrustPlan())?.moving).toBe(false)
  })

  it('is null for a fixed entry, also from an API that sends no line', () => {
    expect(lineView(fixturePlan())).toBeNull()
    const plan = fixturePlan()
    expect(lineView({ ...plan, entry: { ...plan.entry, line: null } })).toBeNull()
  })
})
