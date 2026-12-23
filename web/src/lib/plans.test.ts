import { describe, expect, it } from 'vitest'

import { describePlanEvent, planListPath } from '@/lib/plans'

describe('planListPath', () => {
  it('repeats status, sorted, then the limit', () => {
    expect(planListPath({})).toBe('/plans')
    expect(planListPath({ status: ['proposed', 'armed'], limit: 100 })).toBe(
      '/plans?status=armed&status=proposed&limit=100',
    )
  })
})

describe('describePlanEvent', () => {
  const payload = { side: 'long', setup_type: 'wave_3', timeframe: '1h', reason: null }
  const text = (over: Record<string, unknown>) => describePlanEvent({ ...payload, ...over })

  it('names each kind of change', () => {
    expect(text({ kind: 'proposed' })).toBe('New long plan: wave 3 after wave 2 on 1h')
    expect(text({ kind: 'armed' })).toBe('Long plan armed: entry reached on 1h')
    expect(text({ kind: 'expired', reason: 'bar limit reached' })).toBe(
      'Long plan expired: bar limit reached',
    )
    expect(text({ kind: 'expired' })).toBe('Long plan expired')
    expect(text({ kind: 'dismissed', side: 'short' })).toBe('Short plan dismissed')
    expect(text({ kind: 'taken' })).toBe('Long plan marked taken')
    expect(text({ kind: 'closed' })).toBe('Long plan closed')
    expect(text({ kind: 'reopened' })).toBe('Long plan: match taken back')
  })

  it('adds the portfolio guard', () => {
    expect(text({ kind: 'armed', portfolio_warning: true })).toBe(
      'Long plan armed: entry reached on 1h · portfolio risk above your limit',
    )
  })

  it('is null for a payload it cannot read', () => {
    expect(describePlanEvent({})).toBeNull()
    expect(text({ kind: 'other' })).toBeNull()
    expect(text({ kind: 'proposed', setup_type: 'nope' })).toBeNull()
    expect(text({ kind: 'armed', timeframe: 1 })).toBeNull()
  })
})
