import { beforeEach, describe, expect, it } from 'vitest'

import {
  countSpan,
  countStart,
  needsLogScale,
  useWholeCount,
} from '@/features/scenarios/chart/wholeCount'
import { fixtureBars } from '@/test/candles'
import { fixtureScenarios } from '@/test/scenarioFixtures'

const bars = fixtureBars({ count: 300, tf: '1d' })
const s = fixtureScenarios({ bars, tf: '1d' })[0]!
const MIN = 0.05 // any narrowest spacing does; this one is easy to count with

describe('countSpan', () => {
  it('runs from a little before the first point to the newest bar, with room for targets', () => {
    expect(countSpan(100, 4999, 1100, MIN)).toEqual({
      from: 100 - 4899 * 0.03,
      to: 4999 + 4899 * 0.12,
      cut: false,
    })
  })

  it('does not blow a short count up beyond the usual zoom', () => {
    const span = countSpan(980, 999, 700, MIN)
    expect(span.to).toBe(1009)
    expect(span.to - span.from).toBe(100)
    expect(span.from).toBeLessThan(975)
  })

  it('reaches back before the loaded bars when the count does', () => {
    expect(countSpan(-50, 999, 1100, MIN).from).toBeLessThan(-50)
  })

  it('shows the newest part when the screen is too narrow for all of it', () => {
    const span = countSpan(0, 20_000, 320, MIN)
    expect(span.cut).toBe(true)
    expect(span.to - span.from).toBeCloseTo(6400)
  })

  it('gives up room on the right before the first wave', () => {
    const span = countSpan(200, 6000, 320, MIN)
    expect(span).toMatchObject({ cut: false, from: 200 - 5800 * 0.03 })
    expect(span.to - span.from).toBeCloseTo(6400)
    expect(span.to).toBeGreaterThan(6010)
  })

  it('keeps the newest bar clear of the price labels', () => {
    // A phone: labels 110 px wide in a plot of 320; a desktop's usual room is already enough.
    for (const [start, last] of [
      [100, 4999],
      [980, 999],
    ] as const) {
      const span = countSpan(start, last, 320, MIN, 110)
      const spacing = Math.min(7, 320 / (span.to - span.from))
      expect((span.to - last) * spacing).toBeGreaterThanOrEqual(110 - 1e-6)
    }
    expect(countSpan(100, 4999, 1100, MIN, 110)).toEqual(countSpan(100, 4999, 1100, MIN))
  })

  it('fits 4,900 bars on a desktop and on a phone', () => {
    for (const width of [1100, 320]) expect(countSpan(100, 5000, width, MIN).cut).toBe(false)
  })
})

describe('needsLogScale', () => {
  const at = (low: number, high: number) => ({
    ...s,
    waves: [
      {
        ...s.waves[0]!,
        start: { ...s.waves[0]!.start, price: low },
        end: { ...s.waves[0]!.end, price: high },
      },
    ],
  })

  it('is so when the highest price is more than five times the lowest', () => {
    expect(needsLogScale(at(200, 100_000), [])).toBe(true)
    expect(needsLogScale(at(20_000, 100_000), [])).toBe(false)
    expect(needsLogScale(at(19_999, 100_000), [])).toBe(true)
  })

  it('looks at the candles from the start of the count, without spikes', () => {
    const start = countStart(s)!
    const bar = { ...bars[0]!, low: 1, high: 2, spike: false }
    const flat = at(100, 110)
    expect(needsLogScale(flat, [{ ...bar, time: (start + 60) as never }])).toBe(true)
    expect(needsLogScale(flat, [{ ...bar, time: (start - 60) as never }])).toBe(false)
    expect(needsLogScale(flat, [{ ...bar, time: (start + 60) as never, spike: true }])).toBe(false)
  })
})

describe('asking for the whole count', () => {
  beforeEach(() => useWholeCount.getState().clear())

  it('is a new request each time, also for the same count', () => {
    useWholeCount.getState().show(s)
    const first = useWholeCount.getState().request!.id
    useWholeCount.getState().show(s)
    expect(useWholeCount.getState().request!.id).not.toBe(first)
  })
})
