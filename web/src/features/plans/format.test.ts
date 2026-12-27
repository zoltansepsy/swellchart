import { describe, expect, it } from 'vitest'

import {
  actionsFor,
  decimalsOf,
  expiryShort,
  expiryText,
  formatQty,
  formatRate,
  formatShare,
  formatUsd,
  fromEntry,
  fundingText,
  journalBody,
  journalLabels,
  parsePrice,
  liqMultiple,
  nearEdge,
  planTitle,
  priceRange,
  spotLabel,
  warningInfo,
} from '@/features/plans/format'
import { instruments } from '@/test/fixtures'
import {
  fixtureClosedPlan,
  fixtureExpiredPlan,
  fixturePlan,
  fixtureDismissedPlan,
  fixtureTakenPlan,
} from '@/test/planFixtures'

const NOW = Date.parse('2026-12-21T15:00:00Z')

describe('plan formatting', () => {
  it('names instruments and prices', () => {
    expect(decimalsOf('BTCUSDT@bybit-perp', instruments)).toBe(1)
    expect(decimalsOf('BTCUSDT@binance-spot', instruments)).toBe(2)
    expect(decimalsOf('unknown', instruments)).toBe(2)
    expect(spotLabel('BTCUSDT@binance-spot', instruments)).toBe('spot')
    expect(spotLabel('BTC@cme-continuous', instruments)).toBe('CME')
    expect(spotLabel('unknown', instruments)).toBe('spot')
    expect(planTitle(fixturePlan())).toBe('Long · Wave 3 after wave 2 · 1h')
  })

  it('measures from the entry', () => {
    expect(fromEntry(94_950, 96_980)).toBe('−2.09%')
    expect(nearEdge([101_900, 101_200], 'long')).toBe(101_200)
    expect(nearEdge([93_700, 94_300], 'short')).toBe(94_300)
    expect(liqMultiple(fixturePlan())).toBeCloseTo(15.69, 1)
  })

  it('writes money, shares and sizes', () => {
    expect(formatUsd(4558.06)).toBe('$4,558.06')
    expect(formatUsd(-4)).toBe('−$4.00')
    expect(formatShare(0.009982)).toBe('1.00%')
    expect(formatRate(0.0001)).toBe('0.0100%')
    expect(formatQty(0.047, 'BTCUSDT@bybit-perp')).toBe('0.047 BTC')
  })

  it('says when a plan ends or how it ended', () => {
    expect(expiryText(fixturePlan(), NOW)).toMatch(/^Expires in 18 bars · /)
    expect(expiryShort(fixturePlan(), NOW)).toBe('18 bars')
    expect(expiryText(fixturePlan({ expires_at: '2026-12-21T14:00:00Z' }), NOW)).toBe(
      'Expires at the next bar close',
    )
    expect(expiryText(fixtureTakenPlan(), NOW)).toBe('Taken: open until you log the exit')
    expect(expiryText(fixtureClosedPlan(), NOW)).toMatch(/^Closed /)
    expect(expiryText(fixtureExpiredPlan(), NOW)).toMatch(/^Expired .* · bar limit reached$/)
    expect(expiryText(fixtureDismissedPlan(), NOW)).toMatch(/^Dismissed /)
  })

  it('names warnings and funding', () => {
    expect(warningInfo('gap_beyond_invalidation').title).toBe('Open gap beyond the stop')
    expect(warningInfo('something_new').title).toBe('Warning')
    const sizing = fixturePlan().sizing
    expect(fundingText(sizing)).toBe('≈ $4.10 paid over 3 days at 0.0100% per 8 h')
    expect(
      fundingText({
        ...sizing,
        funding_estimate_usd: -1,
        holding_hours: 30,
        funding_rate: -0.0001,
      }),
    ).toBe('≈ $1.00 received over 30 hours at −0.0100% per 8 h')
  })

  it('labels the journal', () => {
    expect(journalLabels(fixtureClosedPlan().journal, 1, 'long').map((j) => j.label)).toEqual([
      'Marked taken, bought at 96,940.0',
      'Note',
      'Sold at 101,350.0',
    ])
    expect(journalLabels(fixtureClosedPlan().journal, 1, 'short').map((l) => l.label)).toEqual([
      'Marked taken, sold at 96,940.0',
      'Note',
      'Bought at 101,350.0',
    ])
    const [j] = journalLabels(
      [{ id: 1, taken: false, fill_price: null, exit_price: null, notes: 'no', created_at: '' }],
      1,
      'long',
    )
    expect(j?.label).toBe('Note (not taken)')
  })
})

describe('journalBody', () => {
  const body = (...a: Parameters<typeof journalBody>) => journalBody(...a)

  it('marks as taken with an optional fill', () => {
    expect(body('take', 'armed', { price: '', notes: '' })).toEqual({
      ok: true,
      body: { taken: true },
    })
    expect(body('take', 'armed', { price: '96,950', notes: ' in ' })).toEqual({
      ok: true,
      body: { taken: true, fill_price: 96_950, notes: 'in' },
    })
  })

  it('needs a price for a fill or an exit', () => {
    for (const mode of ['fill', 'exit'] as const) {
      expect(body(mode, 'taken', { price: '', notes: '' })).toMatchObject({
        ok: false,
        field: 'price',
      })
    }
    expect(body('exit', 'taken', { price: '101000', notes: '' })).toEqual({
      ok: true,
      body: { taken: true, exit_price: 101_000 },
    })
    for (const price of ['0', '-1', 'abc', 'Infinity']) {
      expect(body('take', 'armed', { price, notes: '' })).toMatchObject({ ok: false })
    }
  })

  it('sends a note as taken only for a taken or closed plan', () => {
    for (const status of ['proposed', 'armed', 'expired', 'dismissed'] as const) {
      expect(body('note', status, { price: '', notes: 'x' })).toEqual({
        ok: true,
        body: { taken: false, notes: 'x' },
      })
    }
    for (const status of ['taken', 'closed'] as const) {
      expect(body('note', status, { price: '', notes: 'x' })).toEqual({
        ok: true,
        body: { taken: true, notes: 'x' },
      })
    }
    expect(body('note', 'armed', { price: '', notes: ' ' })).toMatchObject({ field: 'notes' })
    expect(body('note', 'armed', { price: '', notes: 'x'.repeat(2001) })).toMatchObject({
      field: 'notes',
    })
  })

  it('offers only what the status allows', () => {
    expect(actionsFor('armed')).toEqual(['take', 'note', 'dismiss'])
    expect(actionsFor('expired')).toEqual(['take', 'note'])
    expect(actionsFor('taken')).toEqual(['fill', 'exit', 'note'])
    expect(actionsFor('closed')).toEqual(['note'])
  })
})

describe('a typed price', () => {
  it.each([
    ['101350,5', 101350.5],
    ['101350,50', 101350.5],
    ['101 350,5', 101350.5],
    ['101,350.5', 101350.5],
    ['1,5', 1.5],
    // Ambiguous: three digits after the comma group thousands. The form shows the number.
    ['101,350', 101350],
  ])('reads %s', (text, price) => {
    expect(parsePrice(text)).toBe(price)
    expect(journalBody('exit', 'taken', { price: text, notes: '' })).toEqual({
      ok: true,
      body: { taken: true, exit_price: price },
    })
  })

  it.each(['', '  ', 'abc', '101.350,5', '1,013,50', '0', '-5'])('refuses "%s"', (text) => {
    expect(journalBody('exit', 'taken', { price: text, notes: '' })).toMatchObject({
      ok: false,
      field: 'price',
    })
  })
})

describe('priceRange', () => {
  it('writes one price when both are the same', () => {
    const format = (n: number) => n.toFixed(1)
    expect(priceRange(1, 2, format)).toBe('1.0–2.0')
    expect(priceRange(2, 1, format, ' to ')).toBe('2.0 to 1.0')
    expect(priceRange(3, 3, format)).toBe('3.0')
  })
})
