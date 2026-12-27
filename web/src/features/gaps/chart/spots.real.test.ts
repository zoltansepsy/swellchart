import type { Logical } from 'lightweight-charts'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { nearestEachSide, type Band } from '@/features/gaps/chart/model'
import { gapSpots } from '@/features/gaps/chart/spots'
import { fixtureBars } from '@/test/candles'
import { realChart, stubCanvas } from '@/test/realChart'

const bars = fixtureBars({ count: 300, tf: '1h' })
const close = bars.at(-1)!.close
const high = Math.max(...bars.slice(-60).map((b) => b.high))
const low = Math.min(...bars.slice(-60).map((b) => b.low))

/** A running gap that starts at bar `index`, with its target at `target`. */
const gap = (id: string, target: number, index: number): Band => ({
  id,
  gapId: 1,
  from: bars[index]!.time,
  to: null,
  low: target,
  high: target * 1.002,
  target,
  fillPct: 0,
  direction: 'up',
  status: 'open',
  style: 'open',
  label: `CME gap ${id}`,
  shortLabel: id,
  approximate: false,
})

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

describe('the names of gaps on the real chart', () => {
  it('names a gap that starts at the newest candle further to the left', async () => {
    const chart = realChart('1h', bars)
    const { controller } = chart
    const x = (index: number) => controller.chart.timeScale().logicalToCoordinate(index as Logical)!
    const bands = [gap('above', high * 1.002, 299), gap('below', low * 0.998, 299)]
    expect(nearestEachSide(bands, close).map((b) => b.id)).toEqual(['above', 'below'])
    controller.labels.setSpots(
      'gaps',
      gapSpots(
        bands,
        { tone: 'gap-cme', minSpacing: 0, selected: null, price: close, first: ['above', 'below'] },
        {
          x: () => x(299),
          y: (price) => controller.candles.priceToCoordinate(price),
          spacing: () => 10,
          size: () => controller.chart.paneSize(0),
        },
      ),
    )
    await settled()
    controller.labels.updateAllViews()
    await settled()
    expect(controller.labels.droppedLabels).toEqual([])
    chart.destroy()
  })
})
