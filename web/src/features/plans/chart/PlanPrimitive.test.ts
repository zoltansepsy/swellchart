import type { Logical, SeriesAttachedParameter, SeriesType, Time } from 'lightweight-charts'
import { describe, expect, it, vi } from 'vitest'

import type { ChartColors } from '@/features/chart/colors'
import { planDrawing } from '@/features/plans/chart/drawing'
import { PlanPrimitive } from '@/features/plans/chart/PlanPrimitive'
import { fixturePlan, fixtureThrustPlan } from '@/test/planFixtures'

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

  it('reaches a finger 16 px off a line or a band, and no further', () => {
    const { primitive } = make()
    primitive.setDrawing({ ...drawing, to: null })
    primitive.updateAllViews()
    const at = (price: number, off: number) =>
      primitive.hitTest(300, toY(price) + off, 16)?.externalId
    // The stop is the lowest shape, T1 the highest band.
    expect(at(94_950, 0)).toBe('plan:101:stop')
    expect(at(94_950, 16)).toBe('plan:101:stop')
    expect(at(94_950, 17)).toBeUndefined()
    const top = Math.max(...drawing.bands.map((b) => b.high))
    const highest = drawing.bands.find((b) => b.high === top)!
    expect(at(top, 0)).toBe(highest.id)
    expect(at(top, -16)).toBe(highest.id)
    expect(at(top, -17)).toBeUndefined()
  })

  it('reaches no finger while it is scrolled out of view', () => {
    // It ends 10 px left of the pane: within reach of a finger at the edge, had it been drawn.
    const { primitive } = make(-1)
    primitive.setDrawing(drawing)
    primitive.updateAllViews()
    expect(primitive.hitTest(2, toY(96_980), 16)).toBeNull()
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

describe('PlanPrimitive with a moving entry', () => {
  const thrust = planDrawing(fixtureThrustPlan(), 'perp')
  const path = thrust.lines[0]!.path!

  // Bar i of the path sits at x = 100 + 20 i.
  function moving() {
    const primitive = new PlanPrimitive({
      timeToLogical: (t) => (10 + (2 * (t - path[0]!.time)) / 3600) as Logical,
    })
    primitive.attached({
      chart: {
        timeScale: () => ({ width: () => 800, logicalToCoordinate: (l: number) => l * 10 }),
      },
      series: { priceToCoordinate: toY },
      requestUpdate: () => {},
    } as unknown as SeriesAttachedParameter<Time, SeriesType>)
    primitive.setDrawing(thrust)
    primitive.updateAllViews()
    return primitive
  }

  it('hits the sloped line where it is, not where a level one would be', () => {
    const primitive = moving()
    const bar10 = path[10]!.price
    expect(primitive.hitTest(300, toY(bar10))?.externalId).toBe('plan:108:entry')
    expect(primitive.hitTest(310, toY(bar10 - 20))?.externalId).toBe('plan:108:entry')
    // Eight bars on, the line is well under the first level's height.
    expect(primitive.hitTest(460, toY(path[0]!.price))).toBeNull()
  })

  it('hits a single-price target', () => {
    expect(moving().hitTest(300, toY(102_000) + 3)?.externalId).toBe('plan:108:t1')
  })

  it('draws the guide and a segment per bar', () => {
    const primitive = moving()
    primitive.applyColors({ background: '#000', tone: () => '#abc' } as unknown as ChartColors)
    const lineTo = vi.fn()
    const context = {
      setLineDash: () => {},
      beginPath: () => {},
      moveTo: () => {},
      stroke: () => {},
      lineTo,
    }
    const scope = { context, horizontalPixelRatio: 1, verticalPixelRatio: 1 }
    const target = {
      useBitmapCoordinateSpace: (draw: (s: typeof scope) => void) => draw(scope),
    }
    primitive
      .paneViews()[1]!
      .renderer()!
      .draw(target as never)
    // Guide: 2 segments. Entry: 19 between levels and 1 to the end. Stop and liquidation: 1 each.
    expect(lineTo).toHaveBeenCalledTimes(2 + 20 + 2)
  })
})
