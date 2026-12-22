import { describe, expect, it } from 'vitest'

import {
  formatDuration,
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
    expect(kindLabel({ kind: 'cme_session', tier: 'primary', tf: null })).toBe('Session')
    expect(kindLabel({ kind: 'maintenance', tier: 'primary', tf: null })).toBe('Sat window')
    expect(kindLabel({ kind: 'maintenance', tier: 'minor', tf: null })).toBe('Daily')
    expect(kindLabel({ kind: 'fvg', tier: 'minor', tf: '1h' })).toBe('FVG 1h')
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
    expect(statusInfo({ status: 'partial', tracked: true }).label).toBe('Partial')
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
