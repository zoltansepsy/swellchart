import { describe, expect, it } from 'vitest'

import { badgeText, explanation, limitText } from '@/features/trend/text'
import { trendStates } from '@/test/trendFixtures'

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
