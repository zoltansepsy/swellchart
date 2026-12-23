import { describe, expect, it } from 'vitest'

import { instruments } from '@/test/fixtures'
import { ageText, amountText, priceText, signedText, sizeText } from './format'

const NOW = Date.parse('2026-12-21T15:00:00Z')
const before = (seconds: number) => new Date(NOW - seconds * 1000).toISOString()

describe('account figures', () => {
  it.each([
    [-30, 'just now'],
    [59, 'just now'],
    [60, '1 min ago'],
    [3599, '59 min ago'],
    [3600, '1 h ago'],
    [48 * 3600 - 1, '47 h ago'],
    [48 * 3600, '2 days ago'],
  ])('an age of %i s is "%s"', (seconds, text) => {
    expect(ageText(before(seconds), NOW)).toBe(text)
  })

  it('names the base coin only when the symbol does', () => {
    expect(sizeText(0.05, 'BTCUSDT')).toBe('0.05 BTC')
    expect(sizeText(1.5, 'BTCPERP')).toBe('1.5 BTC')
    expect(sizeText(1000, '1000PEPEUSDT')).toBe('1,000 1000PEPE')
    expect(sizeText(100, 'BTCUSD')).toBe('100')
  })

  it('writes amounts and results with their coin', () => {
    expect(amountText(null, 'USDT')).toBe('—')
    expect(amountText(1234.567891, 'USDT')).toBe('1,234.5679 USDT')
    expect(amountText(-0.00012345, 'BTC')).toBe('−0.00012345 BTC')
    expect(signedText(12.344, 'USDT')).toBe('+12.34 USDT')
    expect(signedText(-12.344, 'USDT')).toBe('−12.34 USDT')
    expect(signedText(-0.001, 'USDT')).toBe('0.00 USDT')
    expect(signedText(0, 'USDT')).toBe('0.00 USDT')
  })

  it("uses a known market's decimals", () => {
    expect(priceText(101_250, 'BTCUSDT@bybit-perp', instruments)).toBe('101,250.0')
    expect(priceText(0.1832, null, instruments)).toBe('0.1832')
    expect(priceText(5, 'DOGEUSDT@bybit-perp', instruments)).toBe('5.00')
    expect(priceText(null, null, instruments)).toBe('—')
  })
})
