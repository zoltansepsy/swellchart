import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { fixtureBars } from '@/test/candles'
import { drawnBy, realChart, stubCanvas } from '@/test/realChart'

import type { LevelLabel } from './types'

const bars = fixtureBars({ count: 300, tf: '1h' })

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

/** The legend's bottom edge: a taller legend pushes the scale down. */
const TALL = 150
const SHORT = 100

/** A level shown only while it is on the pane, 2 px above it under the short legend. */
function levelAbove(): LevelLabel {
  const { controller, destroy } = realChart('1h', bars)
  controller.setLegendBottom(SHORT)
  const price = controller.candles.coordinateToPrice(-2)!
  destroy()
  return {
    id: 'map:cancel',
    kind: 'roadmap',
    price,
    text: 'Cancelled above',
    short: 'Cancelled',
    tone: 'invalidation',
    rank: 12,
    line: 'dashed',
  }
}

type Chart = ReturnType<typeof realChart>
type Step = (chart: Chart) => void

/** The names on the chart after the steps, each laid out before the next one comes. */
async function after(...steps: Step[]) {
  const chart = realChart('1h', bars)
  for (const step of steps) {
    step(chart)
    await settled()
    chart.controller.labels.updateAllViews()
    await settled()
  }
  const texts = drawnBy(chart.controller.labels)
    .filter(([method]) => method === 'fillText')
    .map(([, ...args]) => args as unknown as [string, number, number])
  chart.destroy()
  return texts
}

describe('the labels, however their state was reached', () => {
  const level = levelAbove()
  const legend =
    (bottom: number, width = 500): Step =>
    ({ controller }) => {
      controller.setLegendBottom(bottom)
      controller.labels.setReserved('legend', [{ x: 8, y: 8, w: width, h: bottom - 8 }])
    }
  const labels: Step = ({ controller }) => controller.labels.setLevels('map', [level])

  it('are the same in every order of the legend and the labels', async () => {
    const direct = await after(legend(SHORT), labels)
    expect(await after(labels, legend(SHORT))).toEqual(direct)
    expect(await after(legend(TALL), labels, legend(SHORT))).toEqual(direct)
    expect(await after(labels, legend(TALL), legend(SHORT))).toEqual(direct)
  })

  it('show a level that is on the pane, and drop it once it is not', async () => {
    const names = async (...steps: Step[]) => (await after(...steps)).map(([text]) => text)
    expect(await names(legend(TALL), labels)).toContain('Cancelled above')
    expect(await names(legend(TALL), labels, legend(SHORT))).not.toContain('Cancelled above')
  })

  it('keep a level above the view below the legend, not under it', async () => {
    const own: LevelLabel = {
      ...level,
      id: 'pos:stop',
      kind: 'own',
      price: level.price * 2,
      keep: true,
    }
    // As on a phone: the legend reaches into the column.
    const texts = await after(legend(TALL, 740), ({ controller }) =>
      controller.labels.setLevels('own', [own]),
    )
    const [, , y] = texts.find(([text]) => text.startsWith('Cancelled'))!
    expect(y).toBeGreaterThan(TALL)
  })

  it('put no "+N" button on a legend that fills the corner', async () => {
    const moreWith = async (width: number) => {
      const chart = realChart('1h', bars)
      chart.controller.labels.setLevels('map', [level])
      chart.controller.labels.setReserved('legend', [{ x: 8, y: 8, w: width, h: 590 }])
      await settled()
      chart.controller.labels.updateAllViews()
      const box = chart.controller.labels.moreBox
      chart.destroy()
      return box
    }
    expect((await moreWith(300))!.x).toBeGreaterThan(308)
    expect(await moreWith(780)).toBeNull()
  })
})
