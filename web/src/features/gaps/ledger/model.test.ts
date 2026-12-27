import { describe, expect, it } from 'vitest'

import {
  DEFAULT_LEDGER,
  isDefaultLedger,
  ledgerQuery,
  marketOptions,
  sortGaps,
  type LedgerFilters,
  listFit,
} from '@/features/gaps/ledger/model'
import { gapMarketsFor } from '@/features/gaps/settings'
import { analysisDefaults } from '@/test/settingsFixtures'
import { instruments } from '@/test/fixtures'
import { fixtureGap, ledgerGaps } from '@/test/gapFixtures'

const f = (over: Partial<LedgerFilters> = {}): LedgerFilters => ({ ...DEFAULT_LEDGER, ...over })

describe('ledgerQuery', () => {
  it('asks for open CME gaps of the primary tier by default', () => {
    expect(ledgerQuery(f(), false)).toMatchObject({
      kind: ['cme_session', 'maintenance'],
      tier: ['primary'],
      status: ['open', 'partial'],
      hidden: 'visible',
      limit: 1000,
    })
  })

  it('shows minor gaps from the setting, and the ledger override wins', () => {
    expect(ledgerQuery(f(), true).tier).toBeUndefined()
    expect(ledgerQuery(f({ minor: false }), true).tier).toEqual(['primary'])
    expect(ledgerQuery(f({ minor: true }), false).tier).toBeUndefined()
  })

  it('maps status and market', () => {
    expect(ledgerQuery(f({ status: 'filled', market: 'ES@cme-continuous' }), false)).toMatchObject({
      status: ['filled'],
      instrument: ['ES@cme-continuous'],
    })
    expect(ledgerQuery(f({ status: 'all' }), false).status).toBeUndefined()
  })

  it('FVGs ignore the minor switch and take a timeframe', () => {
    const q = ledgerQuery(f({ kind: 'fvg', fvgTf: '1h', minor: false }), false)
    expect(q).toMatchObject({ kind: ['fvg'], tf: ['1h'] })
    expect(q.tier).toBeUndefined()
    expect(ledgerQuery(f({ kind: 'fvg' }), false).tf).toBeUndefined()
  })
})

describe('sortGaps', () => {
  const name = (key: string) => key.split('@')[0]!
  const ids = (gaps: ReturnType<typeof sortGaps>) => gaps.map((g) => g.id)
  const a = fixtureGap({
    id: 1,
    formed_at: '2026-01-01T00:00:00Z',
    distance_pct: -0.05,
    fill_target: 10,
    age_seconds: 5,
  })
  const b = fixtureGap({
    id: 2,
    formed_at: '2026-03-01T00:00:00Z',
    distance_pct: 0.01,
    fill_target: 30,
    age_seconds: 3,
  })
  const c = fixtureGap({
    id: 3,
    formed_at: '2026-02-01T00:00:00Z',
    distance_pct: null,
    fill_target: 20,
    age_seconds: 4,
  })

  it('sorts by date both ways', () => {
    expect(ids(sortGaps([a, b, c], { column: 'date', dir: 'asc' }, name))).toEqual([1, 3, 2])
    expect(ids(sortGaps([a, b, c], { column: 'date', dir: 'desc' }, name))).toEqual([2, 3, 1])
  })

  it('sorts distance by absolute value, nulls last in both directions', () => {
    expect(ids(sortGaps([a, b, c], { column: 'distance', dir: 'asc' }, name))).toEqual([2, 1, 3])
    expect(ids(sortGaps([a, b, c], { column: 'distance', dir: 'desc' }, name))).toEqual([1, 2, 3])
  })

  it('sorts level, age and fill', () => {
    expect(ids(sortGaps([a, b, c], { column: 'level', dir: 'desc' }, name))).toEqual([2, 3, 1])
    expect(ids(sortGaps([a, b, c], { column: 'age', dir: 'asc' }, name))).toEqual([2, 3, 1])
    const x = fixtureGap({ id: 4, fill_pct: 0.9 })
    const y = fixtureGap({ id: 5, fill_pct: 0.2 })
    const untracked = fixtureGap({ id: 6, tracked: false })
    expect(ids(sortGaps([x, y, untracked], { column: 'fill', dir: 'asc' }, name))).toEqual([
      5, 4, 6,
    ])
  })

  it('sorts market by name, kind by label, spot with nulls last', () => {
    const es = fixtureGap({ id: 7, instrument: 'ES@cme-continuous', spot_equivalent: null })
    const btc = fixtureGap({ id: 8 })
    expect(ids(sortGaps([es, btc], { column: 'market', dir: 'asc' }, name))).toEqual([8, 7])
    expect(ids(sortGaps([es, btc], { column: 'spot', dir: 'desc' }, name))).toEqual([8, 7])
    const fvg = fixtureGap({ id: 9, kind: 'fvg', tier: 'minor', tf: '1h' })
    expect(ids(sortGaps([btc, fvg], { column: 'kind', dir: 'asc' }, name))).toEqual([9, 8])
  })

  it('ranks status untracked, open, partial, filled', () => {
    const list = [
      fixtureGap({ id: 1, status: 'filled' }),
      fixtureGap({ id: 2, status: 'partial' }),
      fixtureGap({ id: 3, status: 'open' }),
      fixtureGap({ id: 4, tracked: false }),
    ]
    expect(ids(sortGaps(list, { column: 'status', dir: 'asc' }, name))).toEqual([4, 3, 2, 1])
  })

  it('is stable for equal keys', () => {
    const list = [fixtureGap({ id: 1 }), fixtureGap({ id: 2 }), fixtureGap({ id: 3 })]
    expect(ids(sortGaps(list, { column: 'level', dir: 'asc' }, name))).toEqual([1, 2, 3])
    expect(ids(sortGaps(list, { column: 'level', dir: 'desc' }, name))).toEqual([1, 2, 3])
  })

  it('does not change its input', () => {
    const list = ledgerGaps()
    const copy = [...list]
    sortGaps(list, { column: 'age', dir: 'asc' }, name)
    expect(list).toEqual(copy)
  })
})

describe('marketOptions and isDefaultLedger', () => {
  const markets = gapMarketsFor(instruments, analysisDefaults)
  it('lists all markets first, then the kind markets', () => {
    expect(marketOptions('cme', markets, instruments).map((o) => o.label)).toEqual([
      'All markets',
      'Bitcoin',
      'S&P 500',
      'Nasdaq',
      'Gold',
      'Oil',
    ])
    expect(marketOptions('fvg', markets, instruments).map((o) => o.value)).toEqual([
      'all',
      'BTCUSDT@binance-spot',
      'BTCUSDT@bybit-perp',
    ])
  })

  it('knows the default filters', () => {
    expect(isDefaultLedger(f())).toBe(true)
    expect(isDefaultLedger(f({ status: 'all' }))).toBe(false)
    expect(isDefaultLedger(f({ minor: true }))).toBe(false)
  })
})

describe('listFit', () => {
  it('takes the table only where it fits', () => {
    expect(listFit(1100, 'cme')).toBe('full')
    expect(listFit(736, 'cme')).toBe('narrow')
    expect(listFit(688, 'cme')).toBe('cards')
    expect(listFit(880, 'fvg')).toBe('narrow')
    expect(listFit(0, 'cme')).toBe('full')
  })
})
