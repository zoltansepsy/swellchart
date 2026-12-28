import { describe, expect, it } from 'vitest'

import { awayShort, targetsName } from '@/features/chart/bar/levels'

describe('how far a level is', () => {
  it('says above or below the price', () => {
    expect(awayShort(175, 100)).toBe('75% above the price')
    expect(awayShort(96.7, 100)).toBe('3.3% below the price')
    expect(awayShort(96.7, 100, true)).toBe('3.3% below')
    expect(awayShort(100.001, 100)).toBe('at the price')
    expect(awayShort(100, null)).toBe('')
  })

  it('names the targets', () => {
    expect(targetsName(1)).toBe('Target 1')
    expect(targetsName(3)).toBe('Targets 1, 2 and 3')
  })
})
