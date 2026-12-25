import { describe, expect, it } from 'vitest'

import { windowText } from '@/features/scenarios/timeWindow'

const window = {
  start: '2026-03-12T00:00:00Z',
  likely: '2026-05-08T00:00:00Z',
  end: '2026-08-04T00:00:00Z',
  basis: '1',
}
const before = new Date('2026-01-01T00:00:00Z')

describe('windowText', () => {
  it('gives the range, the likeliest date and what it is measured by', () => {
    expect(windowText(window, 'Intermediate', '1d', before, 'UTC')).toBe(
      '12 Mar – 4 Aug 2026, most likely around 8 May (0.618–1.618 × wave (1))',
    )
  })

  it('writes the year of a date in another year', () => {
    const across = { ...window, start: '2025-12-12T00:00:00Z' }
    expect(windowText(across, 'Intermediate', '1d', before, 'UTC')).toContain(
      '12 Dec 2025 – 4 Aug 2026',
    )
  })

  it('says when a window is past', () => {
    expect(windowText(window, 'Intermediate', '1d', new Date('2026-09-01T00:00:00Z'), 'UTC')).toBe(
      'The time window ended on 4 Aug 2026.',
    )
  })

  it('dates in the given time zone', () => {
    expect(windowText(window, 'Intermediate', '1d', before, 'America/New_York')).toContain(
      '11 Mar – 3 Aug 2026',
    )
  })

  const short = {
    start: '2026-12-25T06:00:00Z',
    likely: '2026-12-25T09:30:00Z',
    end: '2026-12-25T18:00:00Z',
    basis: '1',
  }

  it('gives clock times below the daily timeframe', () => {
    expect(windowText(short, 'Minor', '1h', before, 'UTC')).toContain(
      '25 Dec 06:00 – 25 Dec 2026 18:00, most likely around 25 Dec 09:30',
    )
    expect(windowText(window, 'Minor', '4h', before, 'UTC')).toContain('12 Mar 00:00 – 4 Aug')
    expect(windowText(short, 'Minor', '1h', new Date('2027-01-01T00:00:00Z'), 'UTC')).toBe(
      'The time window ended on 25 Dec 2026 18:00.',
    )
  })

  it('gives clock times for a window under two days on a daily count', () => {
    expect(windowText(short, 'Intermediate', '1d', before, 'UTC')).toContain('25 Dec 06:00')
    const twoDays = { ...short, end: '2026-12-27T06:00:00Z' }
    expect(windowText(twoDays, 'Intermediate', '1d', before, 'UTC')).not.toContain(':')
  })
})
