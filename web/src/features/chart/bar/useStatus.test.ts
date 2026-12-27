import { describe, expect, it } from 'vitest'

import { priceStatus, type PriceInput } from '@/features/chart/bar/useStatus'
import { instruments, withDelay, withStale } from '@/test/fixtures'

const input: PriceInput = {
  instrument: instruments[0]!,
  market: 'Binance spot',
  replay: null,
  stream: 'live',
  newest: Date.parse('2026-12-21T09:00:00Z'),
  priced: true,
}

describe('the price row', () => {
  it('shows the worst trouble, and the warnings list every one', () => {
    const late = withDelay(['BTCUSDT@binance-spot'])[0]!
    const both = priceStatus({ ...input, instrument: late, stream: 'reconnecting' })
    expect(both.line).toBe('Reconnecting…')
    expect(both.problems.map((p) => p.text)).toEqual([
      'Prices are reconnecting',
      expect.stringMatching(/^Prices arrive about \d+ h late$/),
    ])

    const stale = withStale(['BTCUSDT@binance-spot'])[0]!
    const lost = priceStatus({ ...input, instrument: stale, stream: 'reconnecting' })
    expect(lost).toMatchObject({ kind: 'stale', line: 'no new price' })
    expect(lost.problems).toHaveLength(2)
  })

  it('dates an old price by its newest candle, not by the market list', () => {
    const found = priceStatus({ ...input, stream: 'reconnecting' })
    expect(found.asOf).toMatch(/^as of /)
    expect(priceStatus({ ...input, newest: null, stream: 'reconnecting' }).asOf).toBeNull()
  })

  it('calls nothing live without a price', () => {
    expect(priceStatus({ ...input, priced: false }).line).toBe('Binance spot')
  })
})
