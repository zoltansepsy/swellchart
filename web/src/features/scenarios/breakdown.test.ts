import { describe, expect, it } from 'vitest'

import { breakdownRows } from '@/features/scenarios/breakdown'

describe('breakdownRows', () => {
  it('orders guidelines as the engine does and splits penalties out', () => {
    const { guidelines, penalties } = breakdownRows({
      volume: 0.5,
      w3_extension: 0.8,
      penalty_running_flat: -0.06,
      w2_retrace: 0.9,
      soft_invalidation: -0.1,
      gap_confluence: 0.3,
      fit_with_parent: 0.4,
    })
    expect(guidelines.map((r) => r.key)).toEqual([
      'w2_retrace',
      'w3_extension',
      'volume',
      'fit_with_parent',
      'gap_confluence',
    ])
    expect(guidelines[0]!.label).toBe('Wave 2 retracement')
    expect(penalties.map((r) => r.label)).toEqual(['Running flat', 'Soft invalidation'])
  })
  it('labels the guidelines of the diagonals, triangles and combinations', () => {
    const { guidelines } = breakdownRows({
      combination_legs: 0.4,
      triangle_legs: 0.9,
      diagonal_retrace: 0.7,
      subdivision: 1,
    })
    expect(guidelines.map((r) => [r.key, r.label])).toEqual([
      ['subdivision', 'Subwave structure'],
      ['triangle_legs', 'Triangle legs'],
      ['diagonal_retrace', 'Diagonal waves 2 and 4'],
      ['combination_legs', 'Combination legs'],
    ])
  })
  it('labels the penalty for a wave too large for its degree', () => {
    const { guidelines, penalties } = breakdownRows({ volume: 0.5, penalty_oversized_wave: -0.2 })
    expect(guidelines.map((r) => r.key)).toEqual(['volume'])
    expect(penalties).toEqual([
      { key: 'penalty_oversized_wave', label: 'Wave too large for its degree', value: -0.2 },
    ])
  })
  it('humanises unknown keys and puts them last, alphabetically', () => {
    const { guidelines, penalties } = breakdownRows({
      zeta_thing: 0.1,
      alpha_thing: 0.2,
      channel: 0.5,
      penalty_odd_case: -0.2,
    })
    expect(guidelines.map((r) => r.label)).toEqual(['Channel', 'Alpha thing', 'Zeta thing'])
    expect(penalties[0]!.label).toBe('Odd case')
  })
})
