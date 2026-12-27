import type { UTCTimestamp } from 'lightweight-charts'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { buildDrawing } from '@/features/scenarios/chart/drawing'
import { countSpots, type Where } from '@/features/scenarios/chart/spots'
import { fixtureBars } from '@/test/candles'
import { drawnBy, realChart, stubCanvas } from '@/test/realChart'
import { fixtureScenarios } from '@/test/scenarioFixtures'

const bars = fixtureBars({ count: 300, tf: '1d' })
const newest = bars.at(-1)!
/** Above every candle near the newest, so that only the strip could be in a label's way. */
const ceiling = Math.max(...bars.slice(-40).map((b) => b.high))
const top5 = fixtureScenarios({ bars, tf: '1d' }).slice(0, 5)
const built = buildDrawing(top5, top5[0]!)
/** Every count's last wave ends on the newest candle, at one price. */
const drawing = {
  ...built,
  counts: built.counts.map((count) => ({
    ...count,
    points: count.points.map((point, i) =>
      i === count.points.length - 1
        ? { ...point, time: newest.time as UTCTimestamp, price: ceiling }
        : point,
    ),
  })),
}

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

/** Every count ends on the newest candle, well above it; the earlier waves end further back. */
async function named(quiet = false) {
  const chart = realChart('1d', bars)
  const { controller } = chart
  const where: Where = {
    at: (time, price) => ({
      x: controller.timeToX(time as UTCTimestamp)!,
      y: controller.candles.priceToCoordinate(price)! - (price === ceiling ? 40 : 0),
    }),
    end: () => undefined,
  }
  controller.labels.setQuiet(quiet)
  const spots = countSpots(drawing, where)
  controller.labels.setSpots('scenarios', spots)
  await settled()
  controller.labels.updateAllViews()
  await settled()
  const wave = drawing.counts.at(-1)!.points.at(-1)!.id
  const result = {
    wave,
    lost: controller.labels.droppedLabels.map((l) => l.id),
    ends: spots.filter((s) => s.look === 'outline').map((s) => s.id),
    shared: controller.labels.membersOf(spots.find((s) => s.look === 'outline')!.id),
    more: controller.labels.moreBox,
  }
  chart.destroy()
  return result
}

describe('counts that end at the newest candle', () => {
  it('names the wave that just ended and the other counts, in one shared label', async () => {
    const { wave, lost, ends, shared } = await named()
    expect(lost).not.toContain(wave)
    expect(lost.filter((id) => ends.includes(id))).toEqual([])
    expect([...shared].sort()).toEqual([...ends].sort())
  })

  it('has places well off the point for the shared label, where the near ones are crowded', () => {
    const at = { x: 500, y: 300 }
    const count = countSpots(drawing, { at: () => at, end: () => undefined }).find(
      (s) => s.look === 'outline',
    )!
    const places = count.places(70, 16)
    expect(places.some((p) => p.y + 16 < at.y - 32)).toBe(true)
    expect(places.some((p) => p.y > at.y + 32)).toBe(true)
  })

  it('names the waves of a quiet side chart, which also says what it leaves out', async () => {
    const { wave, lost, more } = await named(true)
    expect(lost).not.toContain(wave)
    expect(more).not.toBeNull()
  })
})

describe('the invalidation line on the real chart', () => {
  it('starts at its wave, not at the left edge of the pane', async () => {
    const chart = realChart('1d', bars)
    const { controller } = chart
    const level = built.levels.find((l) => l.id === built.invalidation!.id)!
    controller.labels.setLevels('scenarios', [level])
    await settled()
    const [move] = drawnBy(controller.labels).filter(([method]) => method === 'moveTo')
    const x = controller.timeToX(built.invalidation!.from)!
    expect(x).toBeGreaterThan(0)
    expect(move![1]).toBeCloseTo(x, 0)
    chart.destroy()
  })
})
