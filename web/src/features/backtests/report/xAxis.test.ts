import { describe, expect, it } from 'vitest'

import { xAxis } from './xAxis'

const upTo = (high: number) => ({
  low: 0,
  high,
  n: 1,
  hits: 0,
  mean_confidence: 0,
  rate: 0,
  ci_low: 0,
  ci_high: 0,
})

describe('xAxis', () => {
  it('ends at 20% for the planner’s own likelihoods', () => {
    const axis = xAxis([upTo(0.08), upTo(0.2)])
    expect(axis.end).toBe(0.2)
    expect(axis.ticks.map((t) => Math.round(t * 100))).toEqual([0, 5, 10, 15, 20])
  })

  it('ends at 50% above that', () => {
    const axis = xAxis([upTo(0.22)])
    expect(axis.end).toBe(0.5)
    expect(axis.ticks).toHaveLength(6)
  })

  it('takes the curve into account, up to 100%', () => {
    const block = { low: 0.4, high: 0.75, n: 1, hits: 0, rate: 0, ci_low: 0, ci_high: 0 }
    expect(xAxis([upTo(0.1)], [block])).toEqual({ end: 1, ticks: [0, 0.25, 0.5, 0.75, 1] })
  })
})
