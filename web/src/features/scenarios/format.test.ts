import { describe, expect, it } from 'vitest'

import {
  inProgressIndex,
  likelihoodText,
  patternName,
  scenarioTitle,
  statusLabel,
  toneForRank,
  triggerWord,
} from '@/features/scenarios/format'
import { fixtureBars } from '@/test/candles'
import { fixtureScenarios } from '@/test/scenarioFixtures'

const scenarios = fixtureScenarios({ bars: fixtureBars({ count: 300, tf: '1d' }), tf: '1d' })

describe('format', () => {
  it('likelihoodText rounds and floors tiny values', () => {
    expect(likelihoodText(0.004)).toBe('<1%')
    expect(likelihoodText(0.005)).toBe('1%')
    expect(likelihoodText(0.414)).toBe('41%')
    expect(likelihoodText(1)).toBe('100%')
  })
  it('toneForRank', () => {
    expect(toneForRank(1)).toBe('scenario-1')
    expect(toneForRank(5)).toBe('scenario-5')
    expect(toneForRank(6)).toBe('accent')
    expect(toneForRank(null)).toBe('accent')
  })
  it('names', () => {
    expect(patternName('leading_diagonal')).toBe('Leading diagonal')
    expect(scenarioTitle({ ...scenarios[0]!, pattern: 'impulse', direction: 'up' })).toBe(
      'Impulse up',
    )
    expect(statusLabel('target_hit')).toBe('Target hit')
    expect(statusLabel(null)).toBe('—')
    expect(triggerWord('close_beyond')).toBe('close beyond')
    expect(triggerWord('trade_through')).toBe('trade through')
  })
  it('inProgressIndex is the first unconfirmed wave, or -1', () => {
    const s = scenarios[0]!
    expect(inProgressIndex(s)).toBe(s.waves.length - 1)
    expect(inProgressIndex({ ...s, waves: s.waves.map((w) => ({ ...w, confirmed: true })) })).toBe(
      -1,
    )
  })
})
