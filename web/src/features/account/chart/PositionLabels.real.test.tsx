import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { position } from '@/test/accountFixtures'
import { fixtureBars } from '@/test/candles'
import { drawnBy, realChart, stubCanvas } from '@/test/realChart'

import { toChartPositions } from '@/features/account/queries'

import { positionLevels, positionWarnings } from './drawing'

const bars = fixtureBars({ count: 300, tf: '1h' })
const close = bars.at(-1)!.close

beforeEach(() => {
  // 6.2 px a sign: no narrower than the chart's 12 px font.
  stubCanvas((text) => text.length * 6.2)
  vi.stubGlobal('requestAnimationFrame', () => 0)
  vi.stubGlobal('cancelAnimationFrame', () => undefined)
})
afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

const settled = () => new Promise<void>((resolve) => setTimeout(resolve))

/** The pane beside the price axis on a 360 px phone (jsdom gives the axis no width). */
const PHONE = 290

/** The column's texts on a pane this wide, as drawn. */
async function drawn(width: number, levels: ReturnType<typeof positionLevels>) {
  const chart = realChart('1h', bars, width)
  chart.controller.labels.setLevels('positions', levels)
  await settled()
  const texts = drawnBy(chart.controller.labels)
    .filter(([method]) => method === 'fillText')
    .map(([, text]) => String(text))
  chart.destroy()
  return texts
}

const chartPosition = (changes: Parameters<typeof position>[0]) =>
  toChartPositions({ positions: [position(changes)] })[0]!

const short = chartPosition({
  side: 'short',
  entry_price: close,
  liq_price: close * 1.01,
  exits: [],
})
const stopped = chartPosition({
  side: 'short',
  entry_price: close,
  liq_price: null,
  exits: [{ kind: 'stop', price: close * 1.005, qty: null, source: 'position' }],
})
const options = { decimals: 2, marginMode: 'cross' as const, asOf: null }

describe('the warnings of a position on a 360 px phone', () => {
  it('says "no stop" whole, with a shorter name', async () => {
    const texts = await drawn(PHONE, positionLevels([short], options))
    expect(texts).toContain('Entry · no stop')
    expect(texts.filter((t) => t.includes('…'))).toEqual([])
  })

  it('says "old" whole on every level', async () => {
    const old = { ...options, asOf: '2026-03-01T10:00:00Z' }
    const texts = await drawn(PHONE, positionLevels([short, stopped], old))
    const names = texts.filter((t) => /[a-z]{3}/i.test(t))
    expect(names.length).toBeGreaterThan(0)
    for (const name of names) {
      expect(name).toContain('old')
      expect(name).not.toContain('…')
    }
  })

  it('keeps the long names where they fit', async () => {
    const texts = await drawn(1200, positionLevels([short], options))
    expect(texts).toContain('Your entry, short 0.12 BTC · no stop')
  })

  it('gives the card the same warnings, apart from its lines', () => {
    expect(positionWarnings(short, 'entry', options)).toEqual(['No stop on this position.'])
  })
})
