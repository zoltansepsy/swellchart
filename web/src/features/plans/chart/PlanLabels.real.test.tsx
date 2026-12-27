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

  it('gives way to the price and the invalid level on a low pane, all but its stop', async () => {
    const at = (price: number, id: string, rank: number) => ({
      id,
      kind: 'count' as const,
      price,
      text: id,
      short: id,
      tone: 'muted' as const,
      rank,
    })
    const chart = realChart('1h', bars, 700, 130)
    const { labels } = chart.controller
    const close = chart.controller.lastClose!
    labels.setLevels('plans', drawing.levels)
    labels.setLevels('price', [at(close, 'Price now', 4)])
    labels.setLevels('scenarios', [at(close * 0.997, 'Invalid below', 5)])
    await settled()
    labels.updateAllViews()
    await settled()
    const lost = labels.droppedLabels.map((l) => l.id)
    expect(lost.length).toBeGreaterThan(0)
    expect(lost).not.toContain('Price now')
    expect(lost).not.toContain('Invalid below')
    expect(lost.filter((id) => id.endsWith(':stop'))).toEqual([])
    expect(lost.some((id) => /:t[123]$/.test(id))).toBe(true)
    chart.destroy()
  })
})
