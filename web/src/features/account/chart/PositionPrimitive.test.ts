import { describe, expect, it, vi } from 'vitest'

import type { PositionDrawing, PositionLine } from './drawing'
import { PILL_STEP, PositionPrimitive } from './PositionPrimitive'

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
function attach(primitive: PositionPrimitive) {
  const requestUpdate = vi.fn()
  primitive.attached({
    requestUpdate,
    chart: { timeScale: () => ({ width: () => 800 }) },
    series: { priceToCoordinate: (p: number) => 1000 - p },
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
