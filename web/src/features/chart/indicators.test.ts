import { describe, expect, it } from 'vitest'

import { ema, macd, rma, rsi } from '@/features/chart/indicators'
import { fixtureBars, mulberry32 } from '@/test/candles'

function close(actual: ArrayLike<number>, expected: number[]) {
  expect(actual.length).toBe(expected.length)
  expected.forEach((e, i) => {
    if (Number.isNaN(e)) expect(actual[i], `index ${i}`).toBeNaN()
    else expect(actual[i], `index ${i}`).toBeCloseTo(e, 9)
  })
}

const N = NaN
// The hand-computed vectors of backend/tests/test_indicators.py.
describe('indicators match the backend', () => {
  it('rsi', () => close(rsi([10, 11, 12, 11, 13, 13], 3), [N, N, N, 200 / 3, 250 / 3, 250 / 3]))

  it('macd', () => {
    const out = macd([1, 2, 4, 8, 16, 32], 2, 3, 2)
    close(out.macd, [N, N, 5 / 6, 11 / 9, 239 / 108, 2791 / 648])
    close(out.signal, [N, N, N, 37 / 36, 589 / 324, 845 / 243])
    close(out.hist, [N, N, N, 7 / 36, 32 / 81, 1613 / 1944])
  })

  it('rma and ema seed with the mean', () => {
    close(rma([1, 2, 3, 4], 2), [N, 1.5, 2.25, 3.125])
    close(ema([1, 2, 3, 4], 3), [N, N, 2, 3])
  })

  it('rising is 100 and flat is 50', () => {
    const rising = Array.from({ length: 9 }, (_, i) => i + 1)
    expect(Array.from(rsi(rising, 3).slice(3))).toEqual(Array(6).fill(100))
    expect(Array.from(rsi(Array(8).fill(5), 3).slice(3))).toEqual(Array(5).fill(50))
  })

  it('has the default warm-up lengths', () => {
    const closes = Array.from({ length: 60 }, (_, i) => 100 + (i % 5))
    const first = (a: Float64Array) => a.findIndex((v) => !Number.isNaN(v))
    expect(first(rsi(closes))).toBe(14)
    const m = macd(closes)
    expect(first(m.macd)).toBe(25)
    expect(first(m.signal)).toBe(33)
    expect(first(m.hist)).toBe(33)
  })

  it('keeps rsi within [0, 100] on random data', () => {
    const rand = mulberry32(3)
    const closes = fixtureBars({ count: 500, tf: '1h', seed: 11 }).map((b) => b.close + rand())
    for (const v of rsi(closes)) if (!Number.isNaN(v)) expect(v >= 0 && v <= 100).toBe(true)
  })

  it('rejects a period below one', () => expect(() => rma([1, 2], 0)).toThrow())
})
