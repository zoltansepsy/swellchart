import type { BarPrice, Logical } from 'lightweight-charts'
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
    expect(after.tickmarksFormatter).toBeFalsy()
    destroy()
  })

  const priceFormat = (controller: ReturnType<typeof chart>['controller']) => {
    const format = controller.candles.options().priceFormat
    if (format.type !== 'custom') throw new Error('no formatter')
    return format
  }

  it('gives the axis its own numbers to measure, and the old formatter back after', async () => {
    const { controller, destroy } = chart()
    const before = priceFormat(controller).formatter
    controller.labels.setLevels('a', [level])
    await settled()
    const on = priceFormat(controller).formatter
    expect([on(123_456.78 as BarPrice), on(1234.5 as BarPrice)]).toEqual(['123,457', '1,234.50'])
    expect(controller.chart.priceScale('right').options().minimumWidth).toBeLessThan(90)
    controller.labels.setLevels('a', [])
    await settled()
    expect(priceFormat(controller).formatter).toBe(before)
    destroy()
  })

  it('makes the numbers again only when a box covers or frees one', async () => {
    const { controller, destroy } = chart()
    const set = async (price: number) => {
      controller.labels.setLevels('a', [{ ...level, price }])
      await settled()
    }
    await set(close)
    const y = controller.candles.priceToCoordinate(close)!
    const price = (dy: number) => controller.candles.coordinateToPrice(y + dy)!
    // The scale asks for two numbers, both well clear of the box.
    priceFormat(controller).tickmarksFormatter!([price(-100), price(100)])
    const apply = vi.spyOn(controller.candles, 'applyOptions')
    await set(price(2))
    await set(price(-3))
    expect(apply).not.toHaveBeenCalled()
    await set(price(100))
    expect(apply.mock.calls.filter(([o]) => 'priceFormat' in o)).toHaveLength(1)
    destroy()
  })

  it('takes the controller up again when the price format changes', async () => {
    const { controller, destroy } = chart()
    controller.labels.setLevels('a', [level])
    await settled()
    controller.configure({ decimals: 4, tickSize: 0.0001, timeframe: '1h' })
    await settled()
    const value = 1.5 as BarPrice
    expect(priceFormat(controller).formatter(value)).toBe('1.5000')
    controller.labels.setLevels('a', [])
    await settled()
    expect(priceFormat(controller).formatter(value)).toBe('1.5000')
    destroy()
  })

  it('leaves the axis to follow the decimals once the labels are gone', async () => {
    const { controller, destroy } = chart()
    const numbers = () =>
      (
        controller.candles.priceFormatter() as unknown as {
          formatTickmarks: (prices: number[]) => string[]
        }
      ).formatTickmarks([1.23456])
    controller.labels.setLevels('a', [level])
    await settled()
    controller.labels.setLevels('a', [])
    await settled()
    expect(numbers()).toEqual(['1.23'])
    controller.configure({ decimals: 4, tickSize: 0.0001, timeframe: '1h' })
    expect(numbers()).toEqual(['1.2346'])
    destroy()
  })

  /** Frames that run, so that the library moves the view and animates. */
  const withFrames = () =>
    vi.stubGlobal('requestAnimationFrame', (paint: (t: number) => void) =>
      Number(setTimeout(() => paint(performance.now()), 4)),
    )
  const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms))

  it('carries a scroll to the newest candle on when labels change meanwhile', async () => {
    withFrames()
    const { controller, destroy } = chart()
    const time = controller.chart.timeScale()
    const end = async (levels: LevelLabel[]) => {
      time.scrollToPosition(-100, false)
      await wait(30)
      controller.act({ type: 'end' })
      await wait(100)
      const under = time.scrollPosition()
      expect(under).toBeGreaterThan(-100)
      expect(under).toBeLessThan(0)
      controller.labels.setLevels('a', levels)
      await wait(600)
      expect(time.scrollPosition()).toBeCloseTo(controller.labels.restingOffset()!)
    }
    controller.labels.setLevels('a', [level])
    await wait(30)
    // The same room: nothing touches the view. A wider column: on to the new resting place.
    await end([{ ...level, price: close * 1.001 }])
    await end([{ ...level, text: 'A much longer name for the entry' }])
    expect(time.options().rightOffset).toBe(4)
    destroy()
  })

  it('takes a name off a candle whose high has changed', async () => {
    const { controller, destroy } = chart()
    const at = bars.length - 30
    const bar = bars[at]!
    controller.labels.setSpots('news', [
      {
        id: 'n',
        text: 'News',
        tone: 'muted',
        rank: 10,
        places: (w, h) => {
          const x = controller.chart.timeScale().logicalToCoordinate(at as Logical)!
          const y = controller.candles.priceToCoordinate(bar.high)!
          return [{ x: x - w / 2, y: y - 14 - h }]
        },
      },
    ])
    await settled()
    controller.labels.updateAllViews()
    expect(controller.labels.dropped).toBe(0)
    // The stored bar replaces the streamed one, with a much higher high.
    const higher = bars.map((b, i) => (i === at ? { ...b, high: b.high * 1.2 } : b))
    controller.setData('k', higher, [])
    await settled()
    controller.labels.updateAllViews()
    expect(controller.labels.dropped).toBe(1)
    destroy()
  })

  it("goes to the newest candle at the labels' room, and moves only a view that rests", async () => {
    // With frames: the library moves the view when it paints.
    vi.stubGlobal('requestAnimationFrame', (paint: (t: number) => void) =>
      Number(setTimeout(() => paint(performance.now()))),
    )
    const painted = () => settled().then(settled)
    const { controller, destroy } = chart()
    const time = controller.chart.timeScale()
    const resting = () => controller.labels.restingOffset()!
    controller.labels.setLevels('a', [level])
    await painted()
    const spacing = () => time.options().barSpacing
    expect(resting()).toBeCloseTo(time.options().rightOffsetPixels! / spacing())
    expect(time.scrollPosition()).toBeCloseTo(resting())

    // Scrolled back: a wider column, a zoom by key and the labels going leave the view.
    time.scrollToPosition(-50, false)
    await painted()
    controller.labels.setLevels('a', [{ ...level, text: 'A much longer name for the entry' }])
    await painted()
    expect(time.scrollPosition()).toBeCloseTo(-50)
    controller.act({ type: 'zoom', dir: 1 })
    await painted()
    expect(time.scrollPosition()).toBeCloseTo(-50)

    controller.goToNewest(false)
    await painted()
    expect(time.scrollPosition()).toBeCloseTo(resting())
    // At rest it follows the room.
    controller.labels.setLevels('a', [level])
    await painted()
    expect(time.scrollPosition()).toBeCloseTo(resting())
    controller.labels.setLevels('a', [])
    await painted()
    expect(time.scrollPosition()).toBeCloseTo(4)

    time.scrollToPosition(-50, false)
    await painted()
    controller.labels.setLevels('a', [level])
    await painted()
    expect(time.scrollPosition()).toBeCloseTo(-50)
    destroy()
  })

  it('answers each layer with its own member of a merged label', async () => {
    const { controller, destroy } = chart()
    controller.labels.setLevels('mine', [level])
    controller.labels.setLevels('counts', [
      { ...level, id: 'count:t1', kind: 'count', rank: 9, keep: false, text: 'Target 1' },
    ])
    await settled()
    const y = controller.candles.priceToCoordinate(close)!
    const x = controller.chart.timeScale().width() - 10
    const hit = (owner?: string) => controller.labels.hitTest(x, y, owner)?.externalId
    expect([hit(), hit('mine'), hit('counts'), hit('other')]).toEqual([
      'pos:entry',
      'pos:entry',
      'count:t1',
      undefined,
    ])
    expect(controller.labels.membersOf('count:t1')).toEqual(['pos:entry', 'count:t1'])
    expect(controller.labels.membersOf('nothing')).toEqual([])
    destroy()
  })

  it('turns the price line off while a "Price now" level draws one', async () => {
    const { controller, destroy } = chart()
    const line = () => controller.candles.options().priceLineVisible
    controller.labels.setLevels('a', [level])
    await settled()
    expect(line()).toBe(true)
    controller.labels.setLevels('b', [{ ...level, id: 'now', kind: 'price', line: 'dotted' }])
    await settled()
    expect(line()).toBe(false)
    controller.labels.setLevels('b', [])
    await settled()
    expect(line()).toBe(true)
    controller.labels.setLevels('b', [{ ...level, id: 'now', kind: 'price', line: 'dotted' }])
    await settled()
    controller.labels.setLevels('a', [])
    controller.labels.setLevels('b', [])
    await settled()
    expect(line()).toBe(true)
    destroy()
  })

  it('names what has no room, keeps names off candles and reserves the button', async () => {
    const { controller, destroy } = chart()
    const listener = vi.fn()
    controller.labels.subscribe(listener)
    const bar = bars.length - 30
    const onCandle = (dy: number) => (w: number, h: number) => {
      const x = controller.chart.timeScale().logicalToCoordinate(bar as Logical)!
      const y = controller.candles.priceToCoordinate(bars[bar]!.high)!
      return [{ x: x - w / 2, y: y + dy - h / 2 }]
    }
    const spot = { tone: 'muted' as const, rank: 10 }
    controller.labels.setSpots('news', [
      { ...spot, id: 'on', text: 'On a candle', places: onCandle(9) },
      { ...spot, id: 'above', text: 'Above it', places: onCandle(-40) },
    ])
    await settled()
    controller.labels.updateAllViews()
    await settled()
    expect(controller.labels.droppedLabels.map((l) => l.id)).toEqual(['on'])
    expect(controller.labels.dropped).toBe(1)
    expect(listener).toHaveBeenCalled()
    expect(controller.labels.moreBox).toMatchObject({ x: 8, h: 20 })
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
    expect(controller.labels.hitTest(right, y + 20, undefined, 14)).toMatchObject({ distance: 10 })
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
