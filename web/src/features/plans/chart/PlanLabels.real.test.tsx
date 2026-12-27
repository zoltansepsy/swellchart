import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { planDrawing } from '@/features/plans/chart/drawing'
import { fixtureBars } from '@/test/candles'
import { planFromBars } from '@/test/planFixtures'
import { drawnBy, realChart, stubCanvas } from '@/test/realChart'

const bars = fixtureBars({ count: 300, tf: '1h', volatility: 0.004 })
const drawing = planDrawing(planFromBars(bars, '1h'), 'perp')

beforeEach(() => {
  stubCanvas((text) => text.length * 6.2)
  vi.stubGlobal('requestAnimationFrame', () => 0)
  vi.stubGlobal('cancelAnimationFrame', () => undefined)
})
afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

const settled = () => new Promise<void>((resolve) => setTimeout(resolve))

/** The column's texts on a pane this size, as drawn. */
async function drawn(width: number, height = 600) {
  const chart = realChart('1h', bars, width, height)
  chart.controller.labels.setLevels('plans', drawing.levels)
  await settled()
  const texts = drawnBy(chart.controller.labels)
    .filter(([method]) => method === 'fillText')
    .map(([, text]) => String(text))
  chart.destroy()
  return texts
}

describe("a plan's names on the real chart", () => {
  it('has a form of the liquidation that a 390 px phone holds', async () => {
    const texts = await drawn(320)
    expect(texts.some((t) => t.startsWith('≈ Plan liq.'))).toBe(true)
    expect(texts.filter((t) => t.includes('…'))).toEqual([])
  })
})
