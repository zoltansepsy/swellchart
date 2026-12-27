import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { ABOVE_STRIP } from '@/features/chart/overlays/bottomBand'
import { releaseSpots } from '@/features/context/chart/marks'
import type { ReleaseMark } from '@/features/context/chart/releaseMarks'
import { fixtureBars } from '@/test/candles'
import { realChart, stubCanvas } from '@/test/realChart'

const bars = fixtureBars({ count: 300, tf: '1d' })
const marks: ReleaseMark[] = [240, 260, 280].map((i) => ({
  time: bars[i]!.time,
  events: ['cpi'],
  state: 'past',
}))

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

describe('the places of the releases on the real chart', () => {
  it('are worked out once a view, and again when the view moves', async () => {
    const chart = realChart('1d', bars)
    const { controller } = chart
    let shift = 0
    const x = vi.fn((time: number) => controller.timeToX(time as never)! - shift)
    controller.labels.setSpots(
      'releases',
      releaseSpots(marks, { x, size: () => controller.chart.paneSize(0) }),
    )
    await settled()
    controller.labels.updateAllViews()
    // Each name asks once or twice: two lookups each to know the view, three for the one working out.
    expect(x.mock.calls.length).toBeLessThanOrEqual(marks.length * 2 * 2 * 2 + marks.length)
    const row = controller.chart.paneSize(0).height - ABOVE_STRIP - 9
    const placed = () =>
      marks.map((m) => controller.labels.membersOf(`release:${m.time}`).length > 0)
    expect(placed()).toEqual([true, true, true])
    // Another view: the lines stand elsewhere, and the places are worked out again.
    shift = 150
    controller.labels.invalidate()
    controller.labels.updateAllViews()
    await settled()
    const names = marks.map((m) => controller.labels.hitTest(x(m.time)!, row, 'releases'))
    expect(names.filter((hit) => hit !== null)).toHaveLength(marks.length)
    chart.destroy()
  })
})
