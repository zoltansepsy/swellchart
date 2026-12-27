import { describe, expect, it } from 'vitest'

import {
  labelWidth,
  MIN_GAP,
  OFF_SCALE_START,
  rulerModel,
  type RulerModel,
} from '@/features/plans/ruler'
import type { Plan } from '@/lib/plans'
import { fixturePlan, fixtureShortPlan, fixtureThrustPlan, pair } from '@/test/planFixtures'

const x = (m: RulerModel, key: string) => m.marks.find((mark) => mark.key === key)!.x

const WIDTHS = [280, 328, 358, 702]

const base = fixturePlan()
const stopAt = (price: number): Plan => ({
  ...base,
  stop: { ...base.stop, price: pair(price) },
  entry: { ...base.entry, zone: null },
})
const liqAt = (price: number): Plan => ({
  ...base,
  sizing: { ...base.sizing, liquidation_price: price },
})
/** The cases the names have to cope with. */
const CASES: Record<string, Plan> = {
  long: base,
  short: fixtureShortPlan(),
  'tight stop, 0.2%': stopAt(96_980 * 0.998),
  'liquidation very near': liqAt(94_700),
  'liquidation very far': liqAt(9_000),
  'thrust with one target': fixtureThrustPlan(),
  'three targets close together': {
    ...base,
    targets: base.targets.map((t, i) => ({
      ...t,
      zone: [101_200 + i * 250, 101_300 + i * 250] as [number, number],
    })),
  },
}

/** Every name is inside the ruler, apart from its row's others, and plainly its own mark's. */
function expectNames(plan: Plan, width: number) {
  const { marks } = rulerModel(plan, 1, width)
  for (const mark of marks) {
    if (mark.lane === null) {
      expect(mark.key).toMatch(/^t/)
      continue
    }
    expect(mark.width).toBe(labelWidth(mark.label))
    expect(mark.start).toBeGreaterThanOrEqual(0)
    expect(mark.start + mark.width).toBeLessThanOrEqual(width + 1e-6)
    for (const other of marks) {
      if (other === mark || other.lane !== mark.lane) continue
      const apart =
        other.start > mark.start
          ? other.start - mark.start - mark.width
          : mark.start - other.start - other.width
      expect(apart).toBeGreaterThanOrEqual(MIN_GAP - 1e-6)
    }
    const centre = mark.start + mark.width / 2
    const own = Math.abs(mark.x * width - centre)
    const plain =
      own <= mark.width / 2 &&
      marks.every((o) => o === mark || Math.abs(o.x * width - centre) > own)
    if (!plain) expect(mark.tick).toBe(true)
  }
}

describe.each(WIDTHS)('the names on a ruler %i px wide', (width) => {
  it.each(Object.keys(CASES))('%s', (name) => expectNames(CASES[name]!, width))
})

describe('the names of a wide ruler', () => {
  it('stand at their own marks: the liquidation not over the stop', () => {
    const marks = rulerModel(base, 1, 702).marks
    for (const key of ['liq', 'stop', 'entry']) {
      const m = marks.find((mark) => mark.key === key)!
      expect(m.tick).toBe(false)
      // Centred on its mark, or against the ruler's end.
      expect(Math.abs(m.start - Math.max(0, m.x * 702 - m.width / 2))).toBeLessThan(1e-6)
    }
  })

  it.each(Object.keys(CASES))('name every target: %s', (name) => {
    expect(rulerModel(CASES[name]!, 1, 702).marks.filter((m) => m.lane === null)).toEqual([])
  })
})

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
  })
})
