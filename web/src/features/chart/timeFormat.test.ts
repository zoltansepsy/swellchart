import { TickMarkType } from 'lightweight-charts'
import { describe, expect, it } from 'vitest'

import { formatBarTime, formatTick } from '@/features/chart/timeFormat'

// 2026-12-21 00:00 UTC
const DAY = Date.UTC(2026, 11, 21) / 1000
const HOUR = DAY + 14 * 3600

describe('formatBarTime', () => {
  it.each(['Europe/Budapest', 'America/New_York', 'Pacific/Auckland'])(
    'labels a daily bar with its UTC date in %s',
    (zone) => {
      expect(formatBarTime(DAY, '1d', zone)).toBe('21 Dec 2026')
      expect(formatBarTime(DAY, '1w', zone)).toBe('21 Dec 2026')
    },
  )

  it('labels intraday bars in the given zone, 24 h', () => {
    expect(formatBarTime(HOUR, '1h', 'Europe/Budapest')).toBe('21 Dec 2026 15:00')
    expect(formatBarTime(HOUR, '15m', 'America/New_York')).toBe('21 Dec 2026 09:00')
    expect(formatBarTime(HOUR, '4h', 'UTC')).toBe('21 Dec 2026 14:00')
  })
})

describe('formatTick', () => {
  it('formats each tick type', () => {
    expect(formatTick(DAY, TickMarkType.Year, '1d', 'Europe/Budapest')).toBe('2026')
    expect(formatTick(DAY, TickMarkType.Month, '1d', 'Europe/Budapest')).toBe('Dec')
    expect(formatTick(DAY, TickMarkType.DayOfMonth, '1d', 'America/New_York')).toBe('21 Dec')
    expect(formatTick(HOUR, TickMarkType.Time, '1h', 'Europe/Budapest')).toBe('15:00')
    expect(formatTick(HOUR, TickMarkType.TimeWithSeconds, '1h', 'UTC')).toBe('14:00')
  })
})
