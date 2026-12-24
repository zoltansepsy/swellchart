import { describe, expect, it } from 'vitest'

import { whyNoPlans } from '@/features/plans/why'
import { summaryWithBest } from '@/test/planEmptyFixtures'
import { analysisDefaults, userDefaults } from '@/test/settingsFixtures'

const SPOT = 'BTCUSDT@binance-spot'
const PERP = 'BTCUSDT@bybit-perp'
const input = {
  risk: userDefaults.risk,
  analysis: analysisDefaults,
  followed: [SPOT],
  summary: summaryWithBest(0.084),
}
const waiting = { kind: 'waiting', minimum: 0.05, rewardToRisk: 2, opposing: 0.5 }

describe('whyNoPlans', () => {
  it.each(['analysis', 'followed'] as const)('does not know without %s', (key) => {
    expect(whyNoPlans({ ...input, [key]: undefined })).toEqual({ kind: 'unknown' })
  })

  it('says when neither the wave series nor the perpetual is followed', () => {
    expect(whyNoPlans({ ...input, followed: ['ETHUSDT@binance-spot'] })).toEqual({
      kind: 'not_following',
    })
    expect(whyNoPlans({ ...input, followed: [PERP] })).toEqual(waiting)
  })

  it('says when a stored minimum is above every count', () => {
    const risk = { ...userDefaults.risk, min_relative_confidence: 0.35 }
    expect(whyNoPlans({ ...input, risk })).toEqual({
      kind: 'likelihood',
      minimum: 0.35,
      best: 0.084,
      stored: 20,
    })
  })

  // Above the share every best count has, so the counts are really compared.
  it.each([0.084, 0.084 - 1e-12])('is waiting when the best count, %s, reaches it', (best) => {
    const risk = { ...userDefaults.risk, min_relative_confidence: 0.084 }
    const summary = summaryWithBest(best)
    expect(whyNoPlans({ ...input, risk, summary })).toEqual({ ...waiting, minimum: 0.084 })
  })

  const high = { ...userDefaults.risk, min_relative_confidence: 0.35 }

  it('is waiting when nothing is analysed yet', () => {
    const summary = { ...summaryWithBest(0.084), timeframes: [] }
    expect(whyNoPlans({ ...input, risk: high, summary })).toMatchObject({ kind: 'waiting' })
  })

  it('says nothing about the likelihood without the counts', () => {
    expect(whyNoPlans({ ...input, risk: high, summary: null })).toEqual({ kind: 'general' })
  })

  it('needs no counts for a minimum the best count always meets', () => {
    expect(whyNoPlans({ ...input, summary: null })).toEqual(waiting)
    // With 10 counts stored, an average one has 10%.
    const risk = { ...userDefaults.risk, min_relative_confidence: 0.1 }
    const waves = { ...analysisDefaults.waves, stored_per_timeframe: 10 }
    const analysis = { ...analysisDefaults, waves }
    expect(whyNoPlans({ ...input, risk, analysis, summary: null })).toMatchObject({
      kind: 'waiting',
    })
    expect(whyNoPlans({ ...input, risk, summary: null })).toEqual({ kind: 'general' })
  })

  it('knows a member follows without the settings', () => {
    expect(whyNoPlans({ ...input, risk: undefined })).toEqual({ kind: 'general' })
  })

  it('has no opposing limit with counter-trend plans on', () => {
    const risk = { ...userDefaults.risk, propose_counter_trend: true }
    expect(whyNoPlans({ ...input, risk })).toEqual({ ...waiting, opposing: null })
  })
})
