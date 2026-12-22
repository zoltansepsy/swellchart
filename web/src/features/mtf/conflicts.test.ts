import { describe, expect, it } from 'vitest'

import {
  conflictLabel,
  conflictsFor,
  otherSide,
  timeframesInConflict,
} from '@/features/mtf/conflicts'
import { mtfSummary } from '@/test/mtfFixtures'

const [first, second, third] = mtfSummary({ conflicts: 3 }).conflicts as [
  ReturnType<typeof mtfSummary>['conflicts'][number],
  ReturnType<typeof mtfSummary>['conflicts'][number],
  ReturnType<typeof mtfSummary>['conflicts'][number],
]
const all = [first, second, third]

describe('conflicts', () => {
  it('finds the conflicts on either side of a timeframe', () => {
    expect(conflictsFor(all, '4h')).toEqual([first, second])
    expect(conflictsFor(all, '1h')).toEqual([first, third])
    expect(conflictsFor(all, '1w')).toEqual([])
  })

  it('names the other side', () => {
    expect(otherSide(first, '4h')).toBe('1h')
    expect(otherSide(first, '1h')).toBe('4h')
  })

  it('words a conflict from either timeframe, with the direction in words', () => {
    expect(conflictLabel(first, '1h')).toBe('1h expects up; 4h expects down')
    expect(conflictLabel(first, '4h')).toBe('4h expects down; 1h expects up')
  })

  it('lists every timeframe in a conflict', () => {
    expect([...timeframesInConflict(all)].sort()).toEqual(['15m', '1d', '1h', '4h'])
    expect(timeframesInConflict([]).size).toBe(0)
  })
})
