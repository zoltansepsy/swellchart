import { describe, expect, it, vi } from 'vitest'

import type { PositionDrawing, PositionLine } from './drawing'
import { TOUCH_HIT } from '@/features/chart/clickTarget'
import { PILL_HEIGHT, PILL_STEP, PositionPrimitive } from './PositionPrimitive'

const line = (id: string, price: number): PositionLine => ({
  id,
  kind: 'stop',
  price,
  tone: 'muted',
  dash: [],
  width: 2,
  label: id,
})

const drawing = (...prices: number[]): PositionDrawing => ({
  lines: prices.map((p, i) => line(`pos:BTCUSDT:0:stop${i}`, p)),
  tags: [],
})

/** One price unit is a pixel, down from 1000. */
function attach(primitive: PositionPrimitive, height = 600) {
  const requestUpdate = vi.fn()
  primitive.attached({
    requestUpdate,
    chart: { timeScale: () => ({ width: () => 800 }) },
    series: {
      priceToCoordinate: (p: number) => 1000 - p,
      getPane: () => ({ getHeight: () => height }),
    },
  } as never)
  return requestUpdate
}

describe('PositionPrimitive', () => {
  it('moves pills apart in price order and leaves the lines at their price', () => {
    const primitive = new PositionPrimitive()
    attach(primitive)
    primitive.setDrawing(drawing(899, 900, 500, 897))
    primitive.updateAllViews()
    // 900 is at y 100; 899 and 897 are stacked under it, 500 keeps its own place.
    expect(primitive.pillPositions).toEqual([100 + PILL_STEP, 100, 500, 100 + 2 * PILL_STEP])
    expect(primitive.hitTest(10, 101)?.externalId).toBe('pos:BTCUSDT:0:stop0')
  })

  it('takes a pointer within 4 px of a line, anywhere across the pane', () => {
    const primitive = new PositionPrimitive()
    attach(primitive)
    primitive.setDrawing(drawing(900))
    primitive.updateAllViews()
    expect(primitive.hitTest(0, 104)?.externalId).toBe('pos:BTCUSDT:0:stop0')
    expect(primitive.hitTest(799, 96)).not.toBeNull()
    expect(primitive.hitTest(10, 105)).toBeNull()
  })

  it('takes the nearest line, from further for a finger', () => {
    const primitive = new PositionPrimitive()
    attach(primitive)
    primitive.setDrawing(drawing(900, 880))
    primitive.updateAllViews()
    expect(primitive.hitTest(0, 114, TOUCH_HIT)?.externalId).toBe('pos:BTCUSDT:0:stop1')
    expect(primitive.hitTest(0, 86, TOUCH_HIT)?.externalId).toBe('pos:BTCUSDT:0:stop0')
    expect(primitive.hitTest(0, 137, TOUCH_HIT)).toBeNull()
  })

  it('pushes the pills back up from the bottom edge', () => {
    const primitive = new PositionPrimitive()
    attach(primitive, 200)
    // At y 195, 197 and 199 in a pane 200 high; the last line is below the pane.
    primitive.setDrawing(drawing(805, 803, 801, 700))
    primitive.updateAllViews()
    const bottom = 200 - PILL_HEIGHT / 2
    expect(primitive.pillPositions.slice(0, 3)).toEqual([
      bottom - 2 * PILL_STEP,
      bottom - PILL_STEP,
      bottom,
    ])
    expect(primitive.pillPositions[3]).toBeNaN()
    expect(primitive.overflow).toBeNull()
  })

  it('says how many labels have no room, and overlaps none', () => {
    const primitive = new PositionPrimitive()
    // Room for three pills.
    attach(primitive, 50)
    const d = drawing(990, 980, 975, 970, 960)
    d.lines[4] = { ...d.lines[4]!, kind: 'entry' }
    primitive.setDrawing(d)
    primitive.updateAllViews()
    expect(primitive.overflow?.count).toBe(3)
    const shown = [...primitive.pillPositions, primitive.overflow!.y]
      .filter((y) => !Number.isNaN(y))
      .sort((a, b) => a - b)
    expect(shown).toHaveLength(3)
    // The entry keeps its label.
    expect(primitive.pillPositions[4]).not.toBeNaN()
    expect(shown[0]).toBeGreaterThanOrEqual(PILL_HEIGHT / 2)
    expect(shown[2]).toBeLessThanOrEqual(50 - PILL_HEIGHT / 2)
    expect(shown[1]! - shown[0]!).toBeGreaterThanOrEqual(PILL_STEP)
    expect(shown[2]! - shown[1]!).toBeGreaterThanOrEqual(PILL_STEP)
  })

  // Numbered in the order the price reaches them: upwards for a short's stops and a long's
  // take-profits, downwards for a long's stops and a short's take-profits.
  it.each([
    ['upwards', [970, 980, 990]],
    ['downwards', [990, 980, 970]],
  ])('keeps the label of the exit reached first, %s', (_, prices) => {
    const primitive = new PositionPrimitive()
    // Room for two pills: one label and "+2 more".
    attach(primitive, 40)
    primitive.setDrawing(drawing(...prices))
    primitive.updateAllViews()
    expect(primitive.pillPositions.map((y) => !Number.isNaN(y))).toEqual([true, false, false])
  })

  it('asks for a redraw only for another drawing', () => {
    const primitive = new PositionPrimitive()
    const requestUpdate = attach(primitive)
    const first = drawing(900)
    primitive.setDrawing(first)
    primitive.setDrawing(first)
    expect(requestUpdate).toHaveBeenCalledTimes(1)
  })

  it('never moves the price scale', () => {
    const primitive = new PositionPrimitive()
    primitive.setDrawing(drawing(1))
    expect(primitive.autoscaleInfo()).toBeNull()
  })
})
