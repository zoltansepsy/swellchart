import { describe, expect, it } from 'vitest'

import defaults from '@/test/settings-defaults.json'
import { fractionToPercent, parseList, parseNumber, percentToFraction } from './units'

describe('parseNumber', () => {
  it.each([
    ['1.5', 1.5],
    ['0,5', 0.5],
    ['25,000', 25000],
    ['25 000', 25000],
    ['25,000.50', 25000.5],
    ['1,234', 1234],
    ['1e-4', 0.0001],
    ['-2', -2],
    ['.5', 0.5],
  ])('reads %j as %d', (text, expected) => {
    expect(parseNumber(text)).toBe(expected)
  })

  it('returns null for empty text and NaN for anything else', () => {
    expect(parseNumber('')).toBeNull()
    expect(parseNumber('  ')).toBeNull()
    expect(parseNumber('abc')).toBeNaN()
    expect(parseNumber('1.2.3')).toBeNaN()
    expect(parseNumber('1,2,3')).toBeNaN()
  })
})

describe('parseList', () => {
  it('splits on commas and whitespace', () => {
    expect(parseList('1.5, 2.5 4,6')).toEqual(['1.5', '2.5', '4', '6'])
    expect(parseList('')).toEqual([])
  })
})

describe('percent conversion', () => {
  it('round trips every percent default exactly', () => {
    for (const f of [
      defaults.user.risk.risk_per_trade,
      defaults.user.risk.fee_per_side,
      defaults.user.risk.slippage,
      defaults.user.risk.stop_buffer_min_pct,
      defaults.user.risk.margin_budget_per_trade,
      defaults.analysis.gaps.min_session_gap_pct,
      defaults.analysis.gaps.min_maintenance_gap_pct,
      defaults.analysis.gaps.seed_match_tolerance_pct,
      defaults.analysis.waves.flat_min_b_retracement,
      defaults.analysis.data.spike_confirm_ratio,
    ]) {
      expect(percentToFraction(fractionToPercent(f))).toBe(f)
    }
  })

  it('has no float noise', () => {
    expect(fractionToPercent(0.0005)).toBe(0.05)
    expect(fractionToPercent(0.0015)).toBe(0.15)
    expect(fractionToPercent(0.07)).toBe(7)
    expect(fractionToPercent(0.9)).toBe(90)
    expect(percentToFraction(0.05)).toBe(0.0005)
  })
})
