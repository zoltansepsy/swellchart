import type { Logical, SeriesAttachedParameter, SeriesType, Time } from 'lightweight-charts'
import { describe, expect, it, vi } from 'vitest'

import { planDrawing } from '@/features/plans/chart/drawing'
import { PlanPrimitive } from '@/features/plans/chart/PlanPrimitive'
import { fixturePlan } from '@/test/planFixtures'

const plan = fixturePlan()
const drawing = planDrawing(plan, 'perp')
const toY = (price: number) => (120_000 - price) / 100

function make() {
  const requestUpdate = vi.fn()
  const primitive = new PlanPrimitive({ timeToLogical: () => 10 as Logical })
  primitive.attached({
    chart: {
      timeScale: () => ({ width: () => 800, logicalToCoordinate: (l: number) => l * 10 }),
    },
    series: { priceToCoordinate: toY },
    requestUpdate,
  } as unknown as SeriesAttachedParameter<Time, SeriesType>)
  return { primitive, requestUpdate }
}

describe('PlanPrimitive', () => {
  it('asks for a redraw only when the drawing changes', () => {
    const { primitive, requestUpdate } = make()
    primitive.setDrawing(drawing)
    primitive.setDrawing(drawing)
    expect(requestUpdate).toHaveBeenCalledTimes(1)
    primitive.setDrawing(null)
    expect(requestUpdate).toHaveBeenCalledTimes(2)
  })

  it('hits lines before bands', () => {
    const { primitive } = make()
    primitive.setDrawing({ ...drawing, to: null })
    primitive.updateAllViews()
    expect(primitive.hitTest(300, toY(96_980))?.externalId).toBe('plan:101:entry')
    expect(primitive.hitTest(300, toY(94_950) + 3)?.externalId).toBe('plan:101:stop')
    expect(primitive.hitTest(300, toY(101_500))?.externalId).toBe('plan:101:t1')
    expect(primitive.hitTest(300, toY(96_000))?.externalId).toBe('plan:101:zone')
    expect(primitive.hitTest(50, toY(96_980))).toBeNull()
  })

  it('gives autoscale its range only while it draws', () => {
    const { primitive } = make()
    expect(primitive.autoscaleInfo()).toBeNull()
    primitive.setDrawing(drawing)
    expect(primitive.autoscaleInfo()).toEqual({
      priceRange: { minValue: 94_950, maxValue: 101_900 },
    })
  })
})
