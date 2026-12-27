import { describe, expect, it } from 'vitest'

import { lastCloseOf } from '@/features/scenarios/lastClose'
import { fixtureBars } from '@/test/candles'

describe('lastCloseOf', () => {
  const [a, b] = fixtureBars({ count: 2, tf: '1d' })

  it('is the close of the newest candle, with the time it closed', () => {
    expect(lastCloseOf([a!, b!], '1d')).toEqual({
      price: b!.close,
      closedAt: (b!.time + 86_400) * 1000,
    })
    expect(lastCloseOf([], '1d')).toBeNull()
  })

  it('skips a candle flagged as a spike', () => {
    expect(lastCloseOf([a!, { ...b!, spike: true }], '1d')?.price).toBe(a!.close)
  })
})
