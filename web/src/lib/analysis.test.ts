import { describe, expect, it } from 'vitest'

import { analysisSummaryPath } from '@/lib/analysis'

describe('analysisSummaryPath', () => {
  it('names the instrument and encodes it', () => {
    expect(analysisSummaryPath('BTCUSDT@binance-spot')).toBe(
      '/analysis/summary?instrument=BTCUSDT%40binance-spot',
    )
  })
})
