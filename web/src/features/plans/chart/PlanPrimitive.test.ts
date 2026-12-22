import type { Logical, SeriesAttachedParameter, SeriesType, Time } from 'lightweight-charts'
import { describe, expect, it, vi } from 'vitest'

import type { ChartColors } from '@/features/chart/colors'
import { planDrawing } from '@/features/plans/chart/drawing'
import { PlanPrimitive } from '@/features/plans/chart/PlanPrimitive'
import { fixturePlan } from '@/test/planFixtures'

const plan = fixturePlan()
const drawing = planDrawing(plan, 'perp')
const toY = (price: number) => (120_000 - price) / 100

function make(logical = 10) {
  const requestUpdate = vi.fn()
  const primitive = new PlanPrimitive({ timeToLogical: () => logical as Logical })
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

  // The pane is 800 wide: the plan ends left of it, or begins right of it.
  it.each([
    ['left', -50, false],
    ['right', 90, false],
    ['in view', 10, true],
  ])('draws only while in view, so no label is left behind (%s)', (_, logical, inView) => {
    const { primitive } = make(logical)
    primitive.setDrawing(drawing)
    primitive.applyColors({ background: '#000', tone: () => '#abc' } as unknown as ChartColors)
    primitive.updateAllViews()
    const fillText = vi.fn()
    const stroke = vi.fn()
    const fillRect = vi.fn()
    const context = {
      measureText: () => ({ width: 30 }),
      fillText,
      stroke,
      fillRect,
      setLineDash: () => {},
      beginPath: () => {},
      moveTo: () => {},
      lineTo: () => {},
    }
    const scope = { context, horizontalPixelRatio: 1, verticalPixelRatio: 1 }
    const target = {
      useBitmapCoordinateSpace: (draw: (s: typeof scope) => void) => draw(scope),
      useMediaCoordinateSpace: (draw: (s: typeof scope) => void) => draw(scope),
    }
    for (const view of primitive.paneViews()) view.renderer().draw(target as never)
    const drawn = [fillText, stroke, fillRect].map((f) => f.mock.calls.length > 0)
    expect(drawn).toEqual([inView, inView, inView])
  })
})
