import { describe, expect, it } from 'vitest'

import { MacdState, RsiState, ema, macd, rma, rsi } from '@/features/chart/indicators'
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

describe('incremental indicators', () => {
  const closes = fixtureBars({ count: 400, tf: '1h', seed: 5 }).map((b) => b.close)
  const get = (c: number[]) => (i: number) => c[i]!
  const same = (a: ArrayLike<number>, b: ArrayLike<number>, n: number) => {
    for (let i = 0; i < n; i++) {
      if (Number.isNaN(b[i]!)) expect(a[i], `index ${i}`).toBeNaN()
      else expect(a[i], `index ${i}`).toBeCloseTo(b[i]!, 9)
    }
  }

  it('equals the full computation', () => {
    const r = new RsiState()
    r.update(get(closes), closes.length)
    same(r.values, rsi(closes), closes.length)
    const m = new MacdState()
    m.update(get(closes), closes.length)
    const full = macd(closes)
    same(m.macd, full.macd, closes.length)
    same(m.signal, full.signal, closes.length)
    same(m.hist, full.hist, closes.length)
  })

  it('stays equal through tail ticks, appended bars and a change in the middle', () => {
    const c = closes.slice(0, 300)
    const r = new RsiState()
    const m = new MacdState()
    r.update(get(c), c.length)
    m.update(get(c), c.length)
    const check = () => {
      same(r.values, rsi(c), c.length)
      const full = macd(c)
      same(m.macd, full.macd, c.length)
      same(m.signal, full.signal, c.length)
      same(m.hist, full.hist, c.length)
    }
    for (let t = 0; t < 5; t++) {
      c[c.length - 1] = c[c.length - 1]! * (1 + (t - 2) / 100)
      r.update(get(c), c.length, c.length - 1)
      m.update(get(c), c.length, c.length - 1)
      check()
    }
    for (let i = 300; i < 330; i++) {
      c.push(closes[i]!)
      r.update(get(c), c.length, c.length - 2)
      m.update(get(c), c.length, c.length - 2)
    }
    check()
    c[100] = c[100]! + 50
    r.update(get(c), c.length, 100)
    m.update(get(c), c.length, 100)
    check()
  })

  it('handles series shorter than the warm-up', () => {
    const c = [1, 2, 3]
    const r = new RsiState()
    r.update(get(c), 3)
    expect(Array.from(r.values.slice(0, 3))).toEqual([NaN, NaN, NaN])
  })
})
