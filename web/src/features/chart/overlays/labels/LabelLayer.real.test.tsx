import type { BarPrice } from 'lightweight-charts'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { fixtureBars } from '@/test/candles'
import { realChart, stubCanvas } from '@/test/realChart'

import type { LevelLabel } from './types'

const bars = fixtureBars({ count: 300, tf: '1h' })
const close = bars.at(-1)!.close

const level: LevelLabel = {
  id: 'pos:entry',
  kind: 'own',
  price: close,
  text: 'Your entry',
  short: 'Your entry',
  tone: 'bull',
  rank: 3,
  keep: true,
}

beforeEach(() => {
  stubCanvas()
  // No frames: the chart lays out when it is asked to, and paints nothing after it is removed.
  vi.stubGlobal('requestAnimationFrame', () => 0)
  vi.stubGlobal('cancelAnimationFrame', () => undefined)
})
afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

const settled = () => new Promise<void>((resolve) => setTimeout(resolve))

describe('LabelLayer on the real library', () => {
  function chart() {
    const made = realChart('1h', bars)
    const { controller } = made
    const options = () => ({
      time: controller.chart.timeScale().options(),
      width: controller.chart.priceScale('right').options().minimumWidth,
      last: controller.candles.options().lastValueVisible,
    })
    return { ...made, options }
  }

  it('changes nothing until a label is asked for', async () => {
    const { controller, options, destroy } = chart()
    const attach = vi.spyOn(controller.candles, 'attachPrimitive')
    controller.labels.setLevels('a', [])
    await settled()
    expect(attach).not.toHaveBeenCalled()
    expect(options().time.rightOffsetPixels).toBeUndefined()
    expect(options()).toMatchObject({ width: 0, last: true })
    destroy()
  })

  it('fixes the axis while it has levels, and puts everything back without them', async () => {
    const { controller, options, destroy } = chart()
    const before = options()
    controller.labels.setLevels('a', [level])
    await settled()
    expect(options().time.rightOffsetPixels).toBeGreaterThan(8)
    expect(options().width).toBeGreaterThanOrEqual(62)
    expect(options().last).toBe(false)

    // The boxes show the price; the numbers of the scale beside them are left out.
    const format = controller.candles.options().priceFormat
    if (format.type !== 'custom' || !format.tickmarksFormatter) throw new Error('no formatter')
    const at = (y: number) => controller.candles.coordinateToPrice(y)!
    const y = controller.candles.priceToCoordinate(close)!
    const away = y > 200 ? y - 100 : y + 100
    const numbers = format.tickmarksFormatter([at(y + 18), at(away), at(2)])
    expect([numbers[0], numbers[2]]).toEqual(['', ''])
    expect(numbers[1]).not.toBe('')

    controller.labels.setLevels('a', [])
    await settled()
    expect(options().time.rightOffsetPixels).toBeUndefined()
    expect(options().time.rightOffset).toBe(before.time.rightOffset)
    expect(options()).toMatchObject({ width: 0, last: true })
    const after = controller.candles.options().priceFormat
    if (after.type !== 'custom') throw new Error('no formatter')
    expect(after.tickmarksFormatter?.([close as BarPrice])[0]).not.toBe('')
    destroy()
  })

  it('tells which label is under the pointer or near a finger', async () => {
    const { controller, destroy } = chart()
    controller.labels.setLevels('a', [level])
    await settled()
    controller.labels.updateAllViews()
    const y = controller.candles.priceToCoordinate(close)!
    const right = controller.chart.timeScale().width() - 10
    expect(controller.labels.hitTest(right, y)).toMatchObject({ externalId: 'pos:entry' })
    expect(controller.labels.hitTest(right, y + 20)).toBeNull()
    expect(controller.labels.hitTest(right, y + 20, 14)).toMatchObject({ distance: 10 })
    expect(controller.labels.dropped).toBe(0)
    destroy()
  })

  it('does nothing once the chart is gone', async () => {
    const { controller, destroy } = chart()
    controller.labels.setLevels('a', [level])
    destroy()
    expect(() => controller.labels.setLevels('a', [])).not.toThrow()
    await settled()
  })
})
