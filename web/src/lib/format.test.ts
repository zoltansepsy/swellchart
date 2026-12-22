import { describe, expect, it } from 'vitest'

import {
  decimalsForTick,
  formatClock,
  formatPct,
  formatPrice,
  formatVolume,
  priceFormatter,
} from '@/lib/format'

describe('decimalsForTick', () => {
  it.each([
    [1, 0],
    [0.1, 1],
    [0.25, 2],
    [0.5, 1],
    [5, 0],
    [0.01, 2],
    [1e-8, 8],
    [2.5e-7, 8],
    [1e21, 0],
  ])('%s → %s', (tick, decimals) => expect(decimalsForTick(tick)).toBe(decimals))
})

describe('formatPrice', () => {
  it('groups thousands and fixes the decimals', () => {
    expect(formatPrice(104250.5, 2)).toBe('104,250.50')
    expect(formatPrice(6012, 0)).toBe('6,012')
  })
  it('shows a dash without a value', () => {
    expect(formatPrice(null, 2)).toBe('—')
    expect(formatPrice(undefined, 2)).toBe('—')
  })
})

describe('formatPct', () => {
  it('signs the value with a true minus', () => {
    expect(formatPct(1.234)).toBe('+1.23%')
    expect(formatPct(-0.5)).toBe('−0.50%')
    expect(formatPct(0)).toBe('0.00%')
    expect(formatPct(-0.001)).toBe('0.00%')
  })
})

describe('formatClock', () => {
  const now = new Date('2026-12-21T15:00:00Z')
  it('shows only the time on the same day', () => {
    expect(formatClock('2026-12-21T13:58:00Z', now, 'UTC')).toBe('13:58')
  })
  it('adds the date on another day', () => {
    expect(formatClock('2026-12-20T14:05:00Z', now, 'UTC')).toBe('20 Dec 14:05')
  })
  it('survives a bad timestamp', () => {
    expect(formatClock('nope', now, 'UTC')).toBe('—')
  })
})

describe('priceFormatter', () => {
  it('keeps one formatter per decimals count', () => {
    expect(priceFormatter(2)).toBe(priceFormatter(2))
    expect(priceFormatter(2)).not.toBe(priceFormatter(0))
    expect(priceFormatter(1).format(104250.55)).toBe('104,250.6')
  })
})

describe('formatVolume', () => {
  it('is compact', () => {
    expect(formatVolume(1234)).toBe('1.2K')
    expect(formatVolume(3_400_000)).toBe('3.4M')
    expect(formatVolume(12)).toBe('12')
    expect(formatVolume(null)).toBe('—')
  })
})
