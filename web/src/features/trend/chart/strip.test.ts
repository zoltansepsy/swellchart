import { describe, expect, it } from 'vitest'

import { barStart, stripSpans, stripSummary } from '@/features/trend/chart/strip'
import type { TrendHistory } from '@/lib/trendFilter'

const at = (day: string) => Date.parse(`${day}T00:00:00Z`) / 1000
const run = (day: string, score: number, size_limit: number) => ({
  known_from: `${day}T00:00:00Z`,
  score,
  size_limit,
})
const history = (through: string, ...runs: TrendHistory['runs']): TrendHistory => ({
  instrument: 'BTCUSD@bitstamp-spot',
  through: `${through}T00:00:00Z`,
  runs,
})

describe('barStart', () => {
  it('takes Monday for a week, from a Sunday, a Monday and across a new year', () => {
    expect(barStart(at('2026-12-20'), '1w')).toBe(at('2026-12-14'))
    expect(barStart(at('2026-12-21'), '1w')).toBe(at('2026-12-21'))
    expect(barStart(at('2027-01-02'), '1w')).toBe(at('2026-12-28'))
    expect(barStart(at('2026-12-21') + 3600, '1d')).toBe(at('2026-12-21'))
  })
})

describe('stripSpans', () => {
  it('gives daily spans, the last one ending a bar after the newest close', () => {
    const spans = stripSpans(
      history(
        '2026-12-20',
        run('2026-12-01', 0, 0),
        run('2026-12-05', 0.5, 0.3),
        run('2026-12-10', 1, 0.6),
      ),
      '1d',
    )
    expect(spans).toEqual([
      { from: at('2026-12-01'), to: at('2026-12-05'), level: 'flat' },
      { from: at('2026-12-05'), to: at('2026-12-10'), level: 'half' },
      { from: at('2026-12-10'), to: at('2026-12-21'), level: 'full' },
    ])
  })

  it('merges neighbours of one level, and takes a score between 0 and 1 as half', () => {
    const spans = stripSpans(
      history('2026-12-20', run('2026-12-01', 0.75, 0.4), run('2026-12-05', 0.5, 0.3)),
      '1d',
    )
    expect(spans).toEqual([{ from: at('2026-12-01'), to: at('2026-12-21'), level: 'half' }])
  })

  it('shows a weekly bar the run in force at its end', () => {
    // Two runs start in the week of 7 December; the later one wins, and joins the week before.
    const spans = stripSpans(
      history(
        '2026-12-23',
        run('2026-11-30', 1, 0.6),
        run('2026-12-08', 0, 0),
        run('2026-12-11', 1, 0.5),
        run('2026-12-15', 0, 0),
      ),
      '1w',
    )
    expect(spans).toEqual([
      { from: at('2026-11-30'), to: at('2026-12-14'), level: 'full' },
      { from: at('2026-12-14'), to: at('2026-12-28'), level: 'flat' },
    ])
  })

  it('is empty without a history', () => {
    const empty: TrendHistory = { instrument: 'x', through: null, runs: [] }
    expect(stripSpans(empty, '1d')).toEqual([])
    expect(stripSummary(empty)).toBeNull()
  })
})

describe('stripSummary', () => {
  it('says since when the filter has been up, over changes of the limit', () => {
    const h = history(
      '2026-12-20',
      run('2026-12-01', 0, 0),
      run('2026-12-12', 0.5, 0.3),
      run('2026-12-15', 1, 0.62),
    )
    expect(stripSummary(h)).toBe('Trend filter: up since 12 Dec, size limit 62%, as of 20 Dec.')
  })

  it('says since when it has been flat', () => {
    expect(stripSummary(history('2026-12-20', run('2026-12-03', 0, 0)))).toBe(
      'Trend filter: flat since 3 Dec, stand aside on the long side, as of 20 Dec.',
    )
  })
})
