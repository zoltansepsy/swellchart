import { describe, expect, it } from 'vitest'

import { gapMarketsFor } from '@/features/gaps/settings'
import {
  buildSeries,
  populationsFor,
  rateCell,
  statsQuery,
  stepPoints,
  followUp,
  xDomain,
  xTicks,
  type Population,
} from '@/features/gaps/stats/model'
import { instruments } from '@/test/fixtures'
import { fixtureStats } from '@/test/gapFixtures'
import { analysisDefaults } from '@/test/settingsFixtures'

const markets = gapMarketsFor(instruments, analysisDefaults)
const session: Population = populationsFor('BTC@cme-continuous', markets)[0]!

describe('populationsFor', () => {
  it('has three populations for a CME market', () => {
    expect(populationsFor('ES@cme-continuous', markets).map((p) => p.id)).toEqual([
      'session',
      'saturday',
      'daily',
    ])
  })

  it('has one per FVG timeframe for an FVG instrument', () => {
    const ps = populationsFor('BTCUSDT@binance-spot', markets)
    expect(ps.map((p) => p.id)).toEqual(['fvg-15m', 'fvg-1h', 'fvg-4h', 'fvg-1d'])
    expect(ps[1]).toMatchObject({
      kind: 'fvg',
      tier: 'minor',
      tf: '1h',
      label: 'Fair value gaps, 1h candles',
    })
  })
})

describe('statsQuery', () => {
  it('groups by the population and asks for curves', () => {
    expect(statsQuery('BTC@cme-continuous', session, 'none')).toEqual({
      instrument: ['BTC@cme-continuous'],
      kind: ['cme_session'],
      tier: ['primary'],
      tf: undefined,
      group_by: ['instrument', 'kind', 'tier', 'tf'],
      curve: true,
    })
  })

  it('adds the split dimension', () => {
    expect(statsQuery('x', session, 'direction').group_by?.at(-1)).toBe('direction')
    expect(statsQuery('x', session, 'size').group_by?.at(-1)).toBe('size_bucket')
    const fvg = populationsFor('BTCUSDT@binance-spot', markets)[1]!
    expect(statsQuery('x', fvg, 'none').tf).toEqual(['1h'])
  })
})

describe('buildSeries', () => {
  it('builds one series for no split', () => {
    const [s, ...rest] = buildSeries(fixtureStats('none'), session, 'none')
    expect(rest).toEqual([])
    expect(s).toMatchObject({
      label: 'Weekend and holiday gaps',
      style: { tone: 'gap-cme', opacity: 1 },
    })
  })

  it('uses the FVG tone for FVGs', () => {
    const fvg = populationsFor('BTCUSDT@binance-spot', markets)[1]!
    expect(buildSeries(fixtureStats('none'), fvg, 'none')[0]!.style.tone).toBe('gap-fvg')
  })

  it('splits by direction with two cues', () => {
    const series = buildSeries(fixtureStats('direction'), session, 'direction')
    expect(series.map((s) => [s.label, s.style.tone, s.style.dash])).toEqual([
      ['Up gaps', 'bull', undefined],
      ['Down gaps', 'bear', '6 4'],
    ])
  })

  it('splits by size with a rising opacity ramp and alternating dashes', () => {
    const series = buildSeries(fixtureStats('size'), session, 'size')
    expect(series.map((s) => s.label)).toEqual(['under 0.5%', '0.5% to 1.5%', 'over 1.5%'])
    expect(series.map((s) => s.style.opacity)).toEqual([0.35, 0.675, 1])
    expect(series.map((s) => s.style.dash)).toEqual([undefined, '2 3', undefined])
  })
})

describe('curve helpers', () => {
  it('prepends (60 s, 100%) and clamps x to 60 s', () => {
    expect(
      stepPoints([
        { seconds: 10, survival: 0.9, at_risk: 5 },
        { seconds: 3600, survival: 0.5, at_risk: 3 },
      ]),
    ).toEqual([
      { x: 60, y: 1 },
      { x: 60, y: 0.9 },
      { x: 3600, y: 0.5 },
    ])
  })

  it('runs the x domain to the longest follow-up, at least an hour', () => {
    const series = buildSeries(fixtureStats('none'), session, 'none')
    expect(xDomain(series)).toEqual([60, 400 * 86_400])
    expect(xDomain([])).toEqual([60, 3600])
  })

  it('follows the data: a population followed 20 days ends there, whatever the horizons', () => {
    const stats = fixtureStats('none')
    const g = stats.groups[0]!
    const rates = g.rates.map((r) => (r.horizon === 'to_date' ? { ...r, seconds: 20 * 86_400 } : r))
    const short = { ...stats, groups: [{ ...g, rates, curve: g.curve!.slice(0, 5) }] }
    const series = buildSeries(short, session, 'none')
    expect(followUp(series[0]!.group)).toBe(20 * 86_400)
    expect(xDomain(series)).toEqual([60, 20 * 86_400])
  })

  it('a curve with no to-date horizon ends at its last step', () => {
    const g = fixtureStats('none').groups[0]!
    expect(followUp({ ...g, rates: g.rates.filter((r) => r.horizon !== 'to_date') })).toBe(
      400 * 86_400,
    )
  })

  it('ticks only inside the domain', () => {
    expect(xTicks([60, 86_400]).map((t) => t.label)).toEqual(['1h', '1d'])
    expect(xTicks([60, 400 * 86_400]).map((t) => t.label)).toEqual([
      '1h',
      '1d',
      '1w',
      '30d',
      '90d',
      '1y',
    ])
  })
})

describe('rateCell', () => {
  it('shows — for a null rate', () => {
    expect(
      rateCell({
        horizon: '90d',
        seconds: 7_776_000,
        rate: null,
        filled: 0,
        censored: 31,
        beyond: 0,
      }).text,
    ).toBe('—')
  })

  it('counts filled plus followed-past for a horizon, with the split in the title', () => {
    const cell = rateCell({
      horizon: '24h',
      seconds: 86_400,
      rate: 0.31,
      filled: 32,
      censored: 3,
      beyond: 16,
    })
    expect(cell).toEqual({
      text: '31%',
      sample: 48,
      title:
        '32 filled by 24 h, 3 still open but younger than 24 h (censored), 16 followed past 24 h unfilled',
    })
  })

  it('counts filled plus censored to date, and shows a decimal under 10%', () => {
    const cell = rateCell({
      horizon: 'to_date',
      seconds: null,
      rate: 0.045,
      filled: 9,
      censored: 40,
      beyond: 0,
    })
    expect(cell.text).toBe('4.5%')
    expect(cell.sample).toBe(49)
  })
})
