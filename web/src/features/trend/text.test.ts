import { describe, expect, it } from 'vitest'

import { badgeText, explanation, isBitcoinKey, limitText, runAt } from '@/features/trend/text'
import { flatWhenPlanned, trendStates } from '@/test/trendFixtures'

describe('limitText', () => {
  it.each([
    [0, '0%'],
    [0.004, 'under 1%'],
    [0.62, '62%'],
    [1, '100%'],
  ])('writes %f as %s', (value, text) => {
    expect(limitText(value)).toBe(text)
  })
})

describe('badgeText', () => {
  it.each([
    ['up', 'Trend filter: up (4 of 4) · size limit 62%'],
    ['half', 'Trend filter: up (3 of 4) · size limit 31%'],
    ['flat', 'Trend filter: flat · stand aside on the long side'],
    ['stale', 'Trend filter: up (4 of 4) · size limit 62%'],
    ['notReady', 'Trend filter: not ready'],
  ] as const)('says the %s state', (name, text) => {
    expect(badgeText(trendStates[name])).toBe(text)
  })
})

describe('explanation', () => {
  it('takes the look-backs from the answer and promises nothing', () => {
    const said = explanation({ ...trendStates.up, look_back_days: [5, 10, 20, 40] }).join(' ')
    expect(said).toContain('5, 10, 20 and 40 days earlier')
    expect(said).not.toMatch(/profit|gain|return|buy|sell/i)
  })
})

describe('runAt', () => {
  const size = (iso: string) => runAt(flatWhenPlanned, iso)?.size_limit ?? null

  it('gives the run in force at a time, from its first instant', () => {
    expect(size('2026-12-22T23:59:59Z')).toBe(0)
    expect(size('2026-12-23T00:00:00Z')).toBe(0.62)
    expect(size('2026-12-01T00:00:00Z')).toBe(0)
  })

  it('gives nothing before the first run or well past the newest close', () => {
    expect(size('2026-11-30T23:59:59Z')).toBeNull()
    expect(size('2026-12-26T00:00:00Z')).toBe(0.62)
    expect(size('2026-12-26T00:00:01Z')).toBeNull()
    expect(
      runAt({ ...flatWhenPlanned, through: null, runs: [] }, '2026-12-23T00:00:00Z'),
    ).toBeNull()
  })
})

describe('isBitcoinKey', () => {
  it('knows Bitcoin series by their symbol', () => {
    expect(isBitcoinKey('BTCUSDT@bybit-perp')).toBe(true)
    expect(isBitcoinKey('BTC@cme')).toBe(true)
    expect(isBitcoinKey('ETHUSDT@bybit-perp')).toBe(false)
  })
})
