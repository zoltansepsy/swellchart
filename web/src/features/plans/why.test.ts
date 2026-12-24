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
  it.each(['risk', 'analysis', 'followed'] as const)('does not know without %s', (key) => {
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
    })
  })

  it('is waiting when a count reaches the minimum exactly', () => {
    expect(whyNoPlans({ ...input, summary: summaryWithBest(0.05) })).toEqual(waiting)
  })

  it('is waiting while there are no counts', () => {
    expect(whyNoPlans({ ...input, summary: null })).toEqual(waiting)
  })

  it('has no opposing limit with counter-trend plans on', () => {
    const risk = { ...userDefaults.risk, propose_counter_trend: true }
    expect(whyNoPlans({ ...input, risk })).toEqual({ ...waiting, opposing: null })
  })
})
