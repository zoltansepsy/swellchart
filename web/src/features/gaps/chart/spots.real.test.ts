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
          newest: () => x(299),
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

  it('keeps the name of an older gap beside its start, not far left of it', () => {
    const where = (newest: number) => ({
      x: () => 400,
      y: () => 100,
      spacing: () => 10,
      newest: () => newest,
      size: () => ({ width: 800, height: 600 }),
    })
    const leftmost = (newest: number) =>
      Math.min(
        ...gapSpots(
          [gap('a', close, 10)],
          { tone: 'gap-cme', minSpacing: 0, selected: null, price: close },
          where(newest),
        )[0]!
          .places(80, 14)
          .map((p) => p.x),
      )
    expect(leftmost(700)).toBe(400 - 80 - 6)
    expect(leftmost(420)).toBe(400 - 80 - 6 - 4 * 40)
  })

  it('draws a line to its gap from a name that stands far left of it', () => {
    const [spot] = gapSpots(
      [gap('a', close, 10)],
      { tone: 'gap-cme', minSpacing: 0, selected: null, price: close },
      {
        x: () => 400,
        y: () => 100,
        spacing: () => 10,
        newest: () => 420,
        size: () => ({ width: 800, height: 600 }),
      },
    )
    const box = (x: number) => ({ x, y: 101, w: 80, h: 18 })
    expect(spot!.leader!(box(400 - 80 - 6))).toBeNull()
    expect(spot!.leader!(box(400 - 80 - 126))).toEqual({ x: 400, y: 100 })
  })
})
