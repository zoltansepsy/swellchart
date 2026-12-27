import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { LevelLabel } from '@/features/chart/overlays/labels/types'
import { countSpan } from '@/features/scenarios/chart/wholeCount'
import { fixtureBars } from '@/test/candles'
import { realChart, stubCanvas } from '@/test/realChart'

// The whole view and the way back on the real Lightweight Charts, as a phone has it.
const bars = fixtureBars({ count: 2000, tf: '1d' })
const price: LevelLabel = {
  id: 'price',
  kind: 'price',
  price: bars.at(-1)!.close,
  text: 'Price now',
  short: 'Price now',
  tone: 'bull',
  rank: 4,
  keep: true,
}

beforeEach(() => stubCanvas((text) => text.length * 7.2))
afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})
const settled = () => new Promise<void>((resolve) => setTimeout(resolve, 80))

async function wholeAndBack() {
  const made = realChart('1d', bars, 390)
  const c = made.controller
  c.labels.setLevels('a', [price])
  await settled()
  await settled()
  const spacing = c.barSpacing
  const span = countSpan(100, 1999, c.plotWidth, 0.03, c.labels.room)
  c.showSpan(span.from, span.to)
  await settled()
  c.showLatest(1.5 * spacing)
  await settled()
  return made
}

describe('back from the whole count', () => {
  it('leaves the newest candle left of the price labels', async () => {
    const { controller: c, destroy } = await wholeAndBack()
    const newest = c.logicalToX((c.loadedBars.length - 1) as never)!
    expect(c.labels.room).toBeGreaterThan(40)
    expect(c.plotWidth - newest).toBeGreaterThanOrEqual(c.labels.room - 3)
    destroy()
  })

  it('does not hand its zoom to the next market', async () => {
    const { controller: c, destroy } = await wholeAndBack()
    c.setData('other', fixtureBars({ count: 1500, tf: '1d' }), [])
    await settled()
    expect(c.barSpacing).toBeCloseTo(7, 0)
    destroy()
  })

  it('keeps the candles above a line over the price pane', async () => {
    const { controller: c, destroy } = realChart('1d', bars, 390)
    const margin = () => c.candles.priceScale().options().scaleMargins.bottom
    const height = c.chart.paneSize(0).height
    c.setFooterTop(height - 100)
    expect(margin()).toBeCloseTo(108 / height, 3)
    c.setFooterTop(null)
    expect(margin()).toBeCloseTo(0.08, 3)
    destroy()
  })
})
