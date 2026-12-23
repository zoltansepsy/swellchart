import { describe, expect, it } from 'vitest'

import {
  initialValues,
  lastYear,
  runAgainHref,
  skipsATimeframe,
  startErrors,
  toBody,
} from '@/features/backtests/startForm'
import { fixtureRun, NOW } from '@/test/backtestFixtures'

const ALL = ['1w', '1d', '4h', '1h', '15m'] as const
const fill = (query = '', equity: number | null = 10_000) =>
  initialValues(new URLSearchParams(query), ALL, equity, NOW, '2017-12-01')

describe('the start form', () => {
  it('opens on all data, without 15m', () => {
    expect(fill()).toEqual({
      from: '2018-01-01',
      to: '2026-12-20',
      timeframes: ['1h', '4h', '1d', '1w'],
      equity: '10000',
    })
    expect(fill('', null).equity).toBe('')
  })

  it('takes a prefill, and ignores what does not read', () => {
    expect(fill('from=2024-02-01&to=2024-03-01&tf=1d,15m')).toMatchObject({
      from: '2024-02-01',
      to: '2024-03-01',
      timeframes: ['15m', '1d'],
    })
    expect(fill('from=2024-02-31&to=2030-01-01&tf=2h')).toEqual(fill())
  })

  it('sends the day after the last one as the exclusive end', () => {
    expect(toBody({ ...fill(), to: '2026-12-20' })).toEqual({
      start: '2018-01-01',
      end: '2026-12-21',
      equity_usd: 10_000,
      timeframes: ['1h', '4h', '1d', '1w'],
    })
    expect(lastYear(NOW)).toEqual({ from: '2025-12-21', to: '2026-12-20' })
  })

  it('refuses dates outside the history and an equity of nothing', () => {
    const errors = (change: object) => startErrors({ ...fill(), ...change }, '2018-01-01', NOW)
    expect(errors({})).toEqual({})
    expect(errors({ from: '2017-12-31' }).from).toBeDefined()
    expect(errors({ to: '2026-12-21' }).to).toBeDefined()
    expect(errors({ from: '2020-01-02', to: '2020-01-01' }).to).toBeDefined()
    expect(errors({ equity: '0' }).equity).toBeDefined()
    expect(errors({ equity: ' ' }).equity).toBeDefined()
  })

  it('knows a gap above the lowest timeframe', () => {
    expect(skipsATimeframe(['1h', '4h', '1d', '1w'], ALL)).toBe(false)
    expect(skipsATimeframe(['1h', '1d', '1w'], ALL)).toBe(true)
  })

  it('runs again with the range that was asked for', () => {
    expect(runAgainHref(fixtureRun())).toBe(
      '/backtests?new=1&from=2018-01-01&to=2026-12-20&tf=1h%2C4h%2C1d%2C1w',
    )
  })
})
