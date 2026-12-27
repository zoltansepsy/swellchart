import { describe, expect, it } from 'vitest'

import { scaleRange } from '@/features/chart/scaleRange'

const candles = { min: 100, max: 160 }

describe('scaleRange', () => {
  it('is the candles when there is nothing else', () => {
    expect(scaleRange(candles, [])).toEqual(candles)
  })

  it('pulls levels in while the candles keep 60% of the height', () => {
    // 60 of 100 is just 60%.
    expect(scaleRange(candles, [60])).toEqual({ min: 60, max: 160 })
    expect(scaleRange(candles, [59])).toEqual(candles)
  })

  it('skips a level that does not fit and tries the next', () => {
    expect(scaleRange(candles, [20, 90, 190])).toEqual({ min: 90, max: 190 })
  })

  it('takes a level inside the range at no cost, and ignores none', () => {
    expect(scaleRange(candles, [null, undefined, 0, 120])).toEqual(candles)
  })

  it('shows what was asked for, whatever it costs', () => {
    expect(scaleRange(candles, [], [20, 400])).toEqual({ min: 20, max: 400 })
  })

  it('pulls nothing in beside a flat candle', () => {
    expect(scaleRange({ min: 100, max: 100 }, [99])).toEqual({ min: 100, max: 100 })
  })

  it('measures a logarithmic scale in logs', () => {
    expect(scaleRange({ min: 100, max: 200 }, [310], [], true).max).toBe(310)
    expect(scaleRange({ min: 100, max: 200 }, [310]).max).toBe(200)
  })
})
