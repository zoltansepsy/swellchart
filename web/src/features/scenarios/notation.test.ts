import { describe, expect, it } from 'vitest'

import {
  capitalize,
  degreeLabel,
  formatBasis,
  formatWaveRefs,
  targetLabel,
} from '@/features/scenarios/notation'
import type { Degree } from '@/lib/contract'

const NUMBERS = ['1', '2', '3', '4', '5']
const LETTERS = ['A', 'B', 'C', 'D', 'E', 'W', 'X', 'Y', 'Z']
const row = (degree: Degree, labels: string[]) => labels.map((l) => degreeLabel(l, degree))

describe('degreeLabel', () => {
  it.each([
    ['Cycle', ['I', 'II', 'III', 'IV', 'V'], ['a', 'b', 'c', 'd', 'e', 'w', 'x', 'y', 'z']],
    ['Primary', ['①', '②', '③', '④', '⑤'], ['Ⓐ', 'Ⓑ', 'Ⓒ', 'Ⓓ', 'Ⓔ', 'Ⓦ', 'Ⓧ', 'Ⓨ', 'Ⓩ']],
    [
      'Intermediate',
      ['(1)', '(2)', '(3)', '(4)', '(5)'],
      ['(A)', '(B)', '(C)', '(D)', '(E)', '(W)', '(X)', '(Y)', '(Z)'],
    ],
    ['Minor', NUMBERS, LETTERS],
    ['Minute', ['i', 'ii', 'iii', 'iv', 'v'], ['a', 'b', 'c', 'd', 'e', 'w', 'x', 'y', 'z']],
    [
      'Minuette',
      ['(i)', '(ii)', '(iii)', '(iv)', '(v)'],
      ['(a)', '(b)', '(c)', '(d)', '(e)', '(w)', '(x)', '(y)', '(z)'],
    ],
  ] as const)('%s', (degree, numbers, letters) => {
    expect(row(degree, NUMBERS)).toEqual(numbers)
    expect(row(degree, LETTERS)).toEqual(letters)
  })

  it('is idempotent: decorated labels pass through', () => {
    expect(degreeLabel('(3)', 'Intermediate')).toBe('(3)')
    expect(degreeLabel('iii', 'Minute')).toBe('iii')
    expect(degreeLabel('③', 'Primary')).toBe('③')
    expect(degreeLabel('(iii)', 'Minuette')).toBe('(iii)')
    for (const d of ['Cycle', 'Primary', 'Intermediate', 'Minute', 'Minuette'] as const) {
      for (const l of [...NUMBERS, ...LETTERS]) {
        const once = degreeLabel(l, d)
        expect(degreeLabel(once, d)).toBe(once)
      }
    }
  })
})

describe('formatWaveRefs', () => {
  it('converts wave references and leaves subwave alone', () => {
    expect(formatWaveRefs('wave 4 overlaps wave 1', 'Intermediate')).toBe(
      'wave (4) overlaps wave (1)',
    )
    expect(formatWaveRefs('wave 3 in progress, subwave 3 of 5', 'Intermediate')).toBe(
      'wave (3) in progress, subwave 3 of 5',
    )
    expect(formatWaveRefs('wave C beyond the end of wave B', 'Minor')).toBe(
      'wave C beyond the end of wave B',
    )
  })
})

describe('formatBasis', () => {
  it('covers the engine basis shapes', () => {
    expect(formatBasis('3 = 1.618 × 1', 'Intermediate')).toBe('(3) = 1.618 × (1)')
    expect(formatBasis('3 = 2.618 × 1', 'Intermediate')).toBe('(3) = 2.618 × (1)')
    expect(formatBasis('5 = 0.618 × 1', 'Minor')).toBe('5 = 0.618 × 1')
    expect(formatBasis('5 = 0.382 × (0→3)', 'Intermediate')).toBe('(5) = 0.382 × (1)–(3)')
    expect(formatBasis('C = 1 × A', 'Intermediate')).toBe('(C) = 1 × (A)')
    expect(formatBasis('C = 1.618 × A', 'Primary')).toBe('Ⓒ = 1.618 × Ⓐ')
    expect(formatBasis('2 = 0.5–0.786 × 1', 'Minute')).toBe('ii = 0.5–0.786 × i')
    expect(formatBasis('B = 0.9–1.05 × A', 'Intermediate')).toBe('(B) = 0.9–1.05 × (A)')
    expect(formatBasis('5 = 1 × widest of 4', 'Intermediate')).toBe('(5) = 1 × widest of (4)')
    expect(formatBasis('C = 1 × widest of B', 'Primary')).toBe('Ⓒ = 1 × widest of Ⓑ')
  })
  it('never touches the coefficient', () => {
    expect(formatBasis('C = 1 × A', 'Cycle')).toBe('c = 1 × a')
  })
  it('returns an unparsable basis unchanged', () => {
    expect(formatBasis('fib cluster', 'Minor')).toBe('fib cluster')
  })
})

describe('targetLabel', () => {
  it('shows the first basis and counts the rest', () => {
    expect(targetLabel(0, [], 'Intermediate')).toBe('T1')
    expect(targetLabel(0, ['3 = 1.618 × 1'], 'Intermediate')).toBe('T1 · (3) = 1.618 × (1)')
    expect(targetLabel(1, ['3 = 1.618 × 1', 'a', 'b'], 'Intermediate')).toBe(
      'T2 · (3) = 1.618 × (1) +2',
    )
  })
  it('capitalizes', () => expect(capitalize('wave (3)')).toBe('Wave (3)'))
})

// The same texts as the backend's test_waves_notation.py.
describe('formatBasis of a correction and of inner waves', () => {
  it.each([
    ['Correction = 0.382 × (0→5)', 'Correction = 0.382 × (1)–(5)'],
    ['Correction at the end of 4', 'Correction at the end of (4)'],
    ['Correction at the start of 4', 'Correction at the start of (4)'],
    ['4 at the end of 4 of 3', '(4) at the end of 4 of (3)'],
    ['4 at the start of 4 of 3', '(4) at the start of 4 of (3)'],
    ['C of 4 = 1 × A of 4', 'C of (4) = 1 × A of (4)'],
    ['C of 2 = 0.618 × A of 2', 'C of (2) = 0.618 × A of (2)'],
  ])('%s', (raw, written) => {
    expect(formatBasis(raw, 'Intermediate')).toBe(written)
  })

  it('writes the lesser waves plain below Minuette', () => {
    expect(formatBasis('C of 4 = 1 × A of 4', 'Minuette')).toBe('c of (iv) = 1 × a of (iv)')
  })
})
