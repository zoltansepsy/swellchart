import { describe, expect, it } from 'vitest'

import {
  bucketText,
  countText,
  dayText,
  durationText,
  lastDay,
  localDayText,
  momentText,
  rangeText,
  rText,
  shareText,
} from '@/lib/backtests'

describe('dates', () => {
  it('shows a day in UTC and the last day of an exclusive range', () => {
    expect(dayText('2025-12-22')).toBe('22 Dec 2025')
    expect(dayText('nonsense')).toBe('—')
    expect(lastDay('2027-01-01')).toBe('2026-12-31')
    expect(rangeText('2025-12-22', '2026-12-22')).toBe('22 Dec 2025 to 21 Dec 2026')
  })
  it('shows a moment with its year', () => {
    expect(momentText('2026-12-20T14:05:00Z', 'UTC')).toBe('20 Dec 2026, 14:05')
    expect(momentText('x')).toBe('—')
  })
  it('gives the day of a moment where the reader is', () => {
    expect(localDayText('2026-12-12T23:30:00Z', 'Europe/Budapest')).toBe('13 Dec 2026')
    expect(localDayText('x')).toBe('—')
  })
})

describe('durationText', () => {
  it.each([
    [0, '<1 min'],
    [59, '<1 min'],
    [60, '1 min'],
    [14 * 60, '14 min'],
    [89 * 60, '89 min'],
    [90 * 60, '1.5 h'],
    [1.84 * 3600, '1.8 h'],
    [2 * 3600, '2 h'],
    [13.4 * 3600, '13 h'],
    [23.4 * 3600, '23 h'],
    [23.6 * 3600, '1 day'],
    [39 * 3600, '1 day 15 h'],
    [50 * 3600, '2 days 2 h'],
  ])('%s seconds is %s', (seconds, text) => {
    expect(durationText(seconds)).toBe(text)
  })
})

describe('figures', () => {
  it('signs R with a true minus and has no sign at zero', () => {
    expect(rText(1.234)).toBe('+1.23R')
    expect(rText(-0.5)).toBe('−0.50R')
    expect(rText(0)).toBe('0.00R')
    expect(rText(-0.001)).toBe('0.00R')
    expect(rText(null)).toBe('—')
  })
  it('shows shares as whole percents', () => {
    expect(shareText(0.426)).toBe('43%')
    expect(shareText(null)).toBe('—')
  })
  it('words the likelihood buckets', () => {
    expect(bucketText('<0.2')).toBe('below 20%')
    expect(bucketText('0.2-0.35')).toBe('20–35%')
    expect(bucketText('0.05-0.06')).toBe('5–6%')
    expect(bucketText('0.055-0.06')).toBe('5.5–6%')
    expect(bucketText('<0.055')).toBe('below 5.5%')
    expect(bucketText('>=0.165')).toBe('16.5% and over')
    expect(bucketText('>=0.8')).toBe('80% and over')
  })
  it('counts', () => {
    expect(countText(1, 'year')).toBe('1 year')
    expect(countText(3214, 'count')).toBe('3,214 counts')
  })
})
