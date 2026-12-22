import { describe, expect, it } from 'vitest'

import { pivotsPath } from '@/lib/pivots'

describe('pivotsPath', () => {
  it('writes the parameters in field order', () => {
    expect(
      pivotsPath({
        limit: 1000,
        sensitivity: 'medium',
        tf: '1h',
        instrument: 'BTCUSDT@binance-spot',
      }),
    ).toBe('/pivots?instrument=BTCUSDT%40binance-spot&tf=1h&sensitivity=medium&limit=1000')
  })

  it('leaves out undefined fields', () => {
    expect(pivotsPath({ instrument: 'ES@cme-continuous', tf: '1d', start: undefined })).toBe(
      '/pivots?instrument=ES%40cme-continuous&tf=1d',
    )
  })
})
