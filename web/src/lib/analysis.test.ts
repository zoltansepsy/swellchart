import { describe, expect, it } from 'vitest'

import { analysisSummaryPath } from '@/lib/analysis'

describe('analysisSummaryPath', () => {
  it('names the instrument and encodes it', () => {
    expect(analysisSummaryPath('BTCUSDT@binance-spot')).toBe(
      '/analysis/summary?instrument=BTCUSDT%40binance-spot',
    )
  })

  it('adds replay and focus parameters in order, with as_of as an ISO time in UTC', () => {
    const path = analysisSummaryPath('BTCUSDT@binance-spot', {
      asOf: Date.UTC(2026, 11, 21, 14) / 1000,
      focus: 'btc-4h-000002',
      focusTf: '1h',
    })
    expect(path).toBe(
      '/analysis/summary?instrument=BTCUSDT%40binance-spot&as_of=2026-12-21T14%3A00%3A00.000Z&focus=btc-4h-000002&focus_tf=1h',
    )
  })

  it('leaves out options that are null', () => {
    expect(analysisSummaryPath('x', { asOf: null, focus: null, focusTf: null })).toBe(
      '/analysis/summary?instrument=x',
    )
  })
})
