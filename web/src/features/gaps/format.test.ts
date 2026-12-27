import { describe, expect, it } from 'vitest'

import {
  durationWords,
  formatDuration,
  gapName,
  gapSentence,
  formatFillPct,
  formatGapDate,
  formatGapTime,
  gapTitle,
  kindLabel,
  kindShort,
  marketLabel,
  decimalsFor,
  statusInfo,
} from '@/features/gaps/format'
import { instruments } from '@/test/fixtures'
import { fixtureGap } from '@/test/gapFixtures'

describe('kind labels', () => {
  it('names every kind and tier', () => {
    expect(kindLabel({ kind: 'cme_session', tier: 'primary', tf: null })).toBe('Weekend or holiday')
    expect(kindLabel({ kind: 'maintenance', tier: 'primary', tf: null })).toBe('Saturday pause')
    expect(kindLabel({ kind: 'maintenance', tier: 'minor', tf: null })).toBe('Daily pause')
    expect(kindLabel({ kind: 'fvg', tier: 'minor', tf: '1h' })).toBe('1h candles')
  })

  it('has short chart labels', () => {
    expect(kindShort({ kind: 'cme_session', tier: 'primary', tf: null })).toBe('CME')
    expect(kindShort({ kind: 'maintenance', tier: 'primary', tf: null })).toBe('CME Sat')
    expect(kindShort({ kind: 'maintenance', tier: 'minor', tf: null })).toBe('CME daily')
    expect(kindShort({ kind: 'fvg', tier: 'minor', tf: '4h' })).toBe('FVG')
  })
})

describe('statusInfo', () => {
  it('says untracked before anything else', () => {
    expect(statusInfo({ status: 'open', tracked: false }).label).toBe('Untracked')
    expect(statusInfo({ status: 'filled', tracked: true }).label).toBe('Filled')
    expect(statusInfo({ status: 'partial', tracked: true }).label).toBe('Partly filled')
    expect(statusInfo({ status: 'open', tracked: true }).label).toBe('Open')
  })
})

describe('formatDuration', () => {
  it.each([
    [0, '<1 min'],
    [59, '<1 min'],
    [60, '1 min'],
    [2_700, '45 min'],
    [3_600, '1 h'],
    [19_800, '5.5 h'],
    [36_000, '10 h'],
    [172_799, '48 h'],
    [172_800, '2 d'],
    [86_400 * 5.5, '5.5 d'],
    [86_400 * 12, '12 d'],
    [86_400 * 59, '59 d'],
    [86_400 * 60, '2 mo'],
    [86_400 * 729, '24 mo'],
    [86_400 * 730, '2 y'],
    [86_400 * 1200, '3.3 y'],
  ])('%s s is %s', (seconds, text) => {
    expect(formatDuration(seconds)).toBe(text)
  })
})

describe('dates and names', () => {
  it('formats in a given zone', () => {
    expect(formatGapDate('2018-12-17T23:01:00Z', 'UTC')).toBe('17 Dec 2018')
    expect(formatGapTime('2018-12-17T23:01:00Z', 'UTC')).toBe('23:01')
    expect(formatGapDate('nope')).toBe('—')
  })

  it('formats fill shares', () => {
    expect(formatFillPct(0.625)).toBe('63%')
    expect(formatFillPct(0)).toBe('0%')
  })

  it('gives a gap an accessible title', () => {
    expect(gapTitle(fixtureGap({ formed_at: '2018-12-17T23:01:00Z' }), instruments, 'UTC')).toBe(
      'BTC session gap up of 17 Dec 2018',
    )
    expect(
      gapTitle(
        fixtureGap({
          kind: 'fvg',
          tier: 'minor',
          tf: '1h',
          direction: 'down',
          instrument: 'BTCUSDT@binance-spot',
        }),
        instruments,
        'UTC',
      ),
    ).toMatch(/^BTCUSDT 1h fair value gap down of /)
  })

  it('finds market labels and decimals, with fallbacks', () => {
    expect(marketLabel('ES@cme-continuous', instruments)).toEqual({ symbol: 'ES', venue: 'CME' })
    expect(marketLabel('XX@nowhere-spot', instruments)).toEqual({ symbol: 'XX', venue: '' })
    expect(decimalsFor('ES@cme-continuous', instruments)).toBe(2)
    expect(decimalsFor('BTC@cme-continuous', instruments)).toBe(0)
    expect(decimalsFor('XX@nowhere-spot', instruments)).toBe(2)
  })
})

describe('the words of a card', () => {
  it('writes a duration in words with the same rounding', () => {
    expect(durationWords(30)).toBe('less than 1 minute')
    expect(durationWords(3_600)).toBe('1 hour')
    expect(durationWords(19_800)).toBe('5.5 hours')
    expect(durationWords(86_400 * 2)).toBe('2 days')
    expect(durationWords(86_400 * 60)).toBe('2 months')
    expect(durationWords(86_400 * 1200)).toBe('3.3 years')
  })

  it('names a gap by market and day, with the year only when it is another', () => {
    const es = fixtureGap({ instrument: 'ES@cme-continuous', formed_at: '2026-12-18T22:00:00Z' })
    expect(gapName(es, instruments, '2026-12-22T00:00:00Z', 'UTC')).toBe('S&P 500 gap, 18 Dec')
    expect(gapName(es, instruments, '2027-01-02T00:00:00Z', 'UTC')).toBe('S&P 500 gap, 18 Dec 2026')
  })

  it('says the kind of gap and which way price jumped', () => {
    const gap = { kind: 'cme_session', tier: 'primary', tf: null, direction: 'up' } as const
    expect(gapSentence(gap)).toBe('Gap up over a weekend or holiday.')
    expect(gapSentence({ ...gap, kind: 'maintenance', direction: 'down' })).toBe(
      'Gap down in the Saturday pause.',
    )
  })
})
