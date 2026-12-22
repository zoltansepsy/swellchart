import { describe, expect, it } from 'vitest'

import { adjacentTimeframe, gridTimeframes } from '@/features/mtf/timeframes'

describe('gridTimeframes', () => {
  it('shows 1w, 1d, 4h and 1h for every main timeframe but 15m', () => {
    for (const main of ['1h', '4h', '1d', '1w'] as const) {
      expect(gridTimeframes(main)).toEqual(['1w', '1d', '4h', '1h'])
    }
  })
  it('drops 1w instead of 15m when 15m is the main timeframe', () => {
    expect(gridTimeframes('15m')).toEqual(['1d', '4h', '1h', '15m'])
  })
})

describe('adjacentTimeframe', () => {
  it('steps up and down the picker order', () => {
    expect(adjacentTimeframe('1h', 1)).toBe('4h')
    expect(adjacentTimeframe('1h', -1)).toBe('15m')
  })
  it('stops at the ends', () => {
    expect(adjacentTimeframe('1w', 1)).toBeNull()
    expect(adjacentTimeframe('15m', -1)).toBeNull()
  })
})
