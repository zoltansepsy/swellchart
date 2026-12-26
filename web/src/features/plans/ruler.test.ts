import { describe, expect, it } from 'vitest'

import {
  ASSUMED_WIDTH,
  labelWidth,
  MIN_GAP,
  OFF_SCALE_START,
  rulerModel,
  type RulerModel,
} from '@/features/plans/ruler'
import type { Plan } from '@/lib/plans'
import {
  allPlans,
  fixturePlan,
  fixtureShortPlan,
  fixtureThrustPlan,
  pair,
} from '@/test/planFixtures'

const x = (m: RulerModel, key: string) => m.marks.find((mark) => mark.key === key)!.x

/** No two labels of one lane overlap at the assumed width. */
function expectNoOverlap(plan: Plan) {
  const model = rulerModel(plan, 1)
  for (const lane of [0, 1]) {
    const boxes = model.marks
      .filter((m) => m.lane === lane)
      .map((m) => {
        const w = labelWidth(m.label) / ASSUMED_WIDTH
        const start = m.at - w / 2
        return [start, start + w] as const
      })
      .sort((a, b) => a[0] - b[0])
    for (let i = 1; i < boxes.length; i++) {
      expect(boxes[i]![0] - boxes[i - 1]![1]).toBeGreaterThanOrEqual(MIN_GAP / ASSUMED_WIDTH - 1e-9)
    }
  }
}

describe('rulerModel', () => {
  it('draws a far liquidation off scale, the rest in true proportion', () => {
    const plan = fixturePlan()
    const model = rulerModel(plan, 1)
    expect(model.liqOffScale).toBe(true)
    expect(model.breakX).not.toBeNull()
    expect(x(model, 'stop')).toBeCloseTo(OFF_SCALE_START, 9)
    expect(model.targets[2]!.x2).toBeCloseTo(0.97, 9)
    const drawn =
      (x(model, 'entry') - x(model, 'stop')) / (model.targets[0]!.x1 - x(model, 'entry'))
    expect(drawn).toBeCloseTo((96_980 - 94_950) / (101_200 - 96_980), 9)
  })

  it('draws a close liquidation to scale, and a short from loss to profit', () => {
    const model = rulerModel(fixtureShortPlan(), 1)
    expect(model.liqOffScale).toBe(false)
    expect(model.breakX).toBeNull()
    expect(x(model, 'liq')).toBeCloseTo(0.03, 9)
    // Prices fall as x rises.
    expect(x(model, 'liq')).toBeLessThan(x(model, 'stop'))
    expect(x(model, 'stop')).toBeLessThan(x(model, 'entry'))
    expect(x(model, 'entry')).toBeLessThan(x(model, 't1'))
    expect(x(model, 't1')).toBeLessThan(x(model, 't2'))
    const liqToStop = (x(model, 'stop') - x(model, 'liq')) / (x(model, 'entry') - x(model, 'stop'))
    expect(liqToStop).toBeCloseTo((101_050 - 99_120) / (99_120 - 97_450), 9)
  })

  it('copes without a zone, with one target or none', () => {
    const base = fixturePlan()
    const model = rulerModel(
      { ...base, entry: { ...base.entry, zone: null }, targets: base.targets.slice(0, 1) },
      1,
    )
    expect(model.zone).toBeNull()
    expect(model.marks.map((m) => m.key).sort()).toEqual(['entry', 'liq', 'stop', 't1'])
    const none = rulerModel({ ...base, targets: [] }, 1)
    expect(none.reward).toBeNull()
    expect(x(none, 'entry')).toBeLessThan(0.97)
  })

  it('keeps labels apart, also with a very close stop', () => {
    for (const plan of allPlans()) expectNoOverlap(plan)
    const base = fixturePlan()
    expectNoOverlap({
      ...base,
      stop: { ...base.stop, price: pair(96_980 * 0.998) },
      entry: { ...base.entry, zone: null },
    })
  })

  it('keeps the names of the liquidation, stop and entry at their own marks', () => {
    const base = fixturePlan()
    const cramped = {
      ...base,
      stop: { ...base.stop, price: pair(96_780) },
      entry: { ...base.entry, zone: null },
    }
    for (const plan of [...allPlans(), fixtureThrustPlan(), cramped]) {
      for (const mark of rulerModel(plan, 1).marks) {
        if (mark.key.startsWith('t')) continue
        expect(mark.lane).not.toBeNull()
        // The name reaches over its own mark, or ends right beside it.
        const half = labelWidth(mark.label) / 2 / ASSUMED_WIDTH
        expect(Math.abs(mark.at - mark.x)).toBeLessThanOrEqual(half + MIN_GAP / ASSUMED_WIDTH)
      }
    }
  })

  it('says it all in one sentence', () => {
    expect(rulerModel(fixturePlan(), 1).description).toBe(
      'Risk ruler, long, loss side to profit side: liquidation ≈65,138.6 (−32.83% from entry, off scale), stop 94,950.0 (−2.09%), entry 96,980.0, target 1 101,200.0 to 101,900.0 (+4.35%), target 2 104,600.0 to 105,400.0 (+7.86%), target 3 109,900.0 to 110,800.0 (+13.32%). The liquidation is 15.7 times as far as the stop.',
    )
  })
})

describe('rulerModel for a triangle thrust', () => {
  it('says the entry moves and writes its single-price target once', () => {
    const model = rulerModel(fixtureThrustPlan(), 1)
    expect(model.description).toContain('entry 97,400.0, moving with the B–D line')
    expect(model.description).toContain('target 1 102,000.0 (')
    expectNoOverlap(fixtureThrustPlan())
  })
})
