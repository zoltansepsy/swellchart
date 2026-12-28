import { describe, expect, it } from 'vitest'

import { stampText } from '@/features/account/text'
import { toChartPositions, type ChartPosition } from '@/features/account/queries'
import { position } from '@/test/accountFixtures'
import {
  describePositionHit,
  positionWarnings,
  groupExits,
  parsePositionHit,
  positionLevels,
  positionSummary,
  type DrawOptions,
} from './drawing'

const chart = (changes: Parameters<typeof position>[0] = {}): ChartPosition =>
  toChartPositions({ positions: [position(changes)] })[0]!

const options: DrawOptions = { asOf: null, marginMode: 'isolated', decimals: 1 }
const AT = '2026-12-23T09:50:00Z'
const old: DrawOptions = { ...options, asOf: AT }

const labels = (p: ChartPosition, o = options) => positionLevels([p], o).map((l) => l.text)

describe('toChartPositions', () => {
  it('keeps what is drawn and drops positions without an instrument', () => {
    const found = toChartPositions({
      positions: [position(), position({ symbol: 'DOGEUSDT', instrument: null })],
    })
    expect(found).toHaveLength(1)
    expect(found[0]).toMatchObject({ symbol: 'BTCUSDT', trailing: false, stop_covers_all: true })
    expect(found[0]).not.toHaveProperty('mark_price')
    expect(found[0]).not.toHaveProperty('read_at')
  })
})

describe('positionLevels', () => {
  const names = (p: ChartPosition, o = options) => positionLevels([p], o).map((l) => l.short)

  it('asks for entry, stop, take-profit and liquidation', () => {
    const levels = positionLevels([chart()], options)
    expect(levels.map((l) => [l.id, l.text, l.price, l.tone, l.line, l.rank, l.keep])).toEqual([
      ['pos:BTCUSDT:0:entry0', 'Your entry, long 0.12 BTC', 101_250, 'bull', 'solid', 3, true],
      ['pos:BTCUSDT:0:stop0', 'Your stop', 98_000, 'invalidation', 'dashed', 2, true],
      ['pos:BTCUSDT:0:tp0', 'Your take profit 0.05 BTC', 110_000, 'target', 'dashed', 3.5, true],
      ['pos:BTCUSDT:0:liq0', 'Your liquidation', 91_420, 'invalidation', 'dotted', 1, true],
    ])
    expect(new Set(levels.map((l) => l.group))).toEqual(new Set(['BTCUSDT:0']))
    expect(names(chart())).toEqual(['Your entry', 'Your stop', 'Take profit', 'Liquidation'])
    // On a small phone too, only a take profit may fold.
    expect(levels.map((l) => l.stays)).toEqual([true, true, false, true])
  })

  it('names partial sizes, merges exits at one shown price', () => {
    const p = chart({
      exits: [
        { kind: 'stop', price: 99_000, qty: 0.05, source: 'order' },
        { kind: 'stop', price: 98_000, qty: 0.03, source: 'order' },
        { kind: 'take_profit', price: 110_000.01, qty: 0.05, source: 'order' },
        { kind: 'take_profit', price: 110_000.02, qty: 0.02, source: 'order' },
        { kind: 'take_profit', price: 120_000, qty: 0.05, source: 'order' },
        { kind: 'take_profit', price: 130_000, qty: 0.01, source: 'order' },
      ],
    })
    expect(labels(p)).toEqual([
      'Your entry, long 0.12 BTC',
      'Your stop 0.05 BTC',
      'Your stop 0.03 BTC',
      'Your take profit 0.07 BTC',
      'Your take profit 0.05 BTC',
      'Your take profit 0.01 BTC',
      'Your liquidation',
    ])
    // The stop reached first is never folded away, nor is a stop at all.
    const levels = positionLevels([p], options)
    expect(levels.filter((l) => l.fold).map((l) => l.price)).toEqual([110_000.01, 120_000, 130_000])
    // Only the two take profits the price gets to first may not be dropped.
    expect(levels.filter((l) => !l.keep).map((l) => l.price)).toEqual([130_000])
  })

  it('says on the entry that the stops close only part', () => {
    const p = chart({
      stop_covers_all: false,
      exits: [{ kind: 'stop', price: 98_000, qty: 0.05, source: 'order' }],
    })
    expect(labels(p)[0]).toBe('Your entry, long 0.12 BTC · stop for part')
    expect(names(p)[0]).toBe('Your entry · stop for part')
  })

  it('lets "whole position" win, also when sizes add up to it', () => {
    const p = chart({
      exits: [
        { kind: 'stop', price: 98_000, qty: 0.05, source: 'order' },
        { kind: 'stop', price: 98_000, qty: null, source: 'position' },
        { kind: 'take_profit', price: 110_000, qty: 0.07, source: 'order' },
        { kind: 'take_profit', price: 110_000, qty: 0.05, source: 'order' },
      ],
    })
    expect(groupExits(p, 'stop', 1)).toEqual([{ price: 98_000, qty: null }])
    expect(groupExits(p, 'take_profit', 1)).toEqual([{ price: 110_000, qty: null }])
  })

  it('says when there is no stop, or only a trailing one, which is not drawn', () => {
    expect(labels(chart({ exits: [] }))[0]).toBe('Your entry, long 0.12 BTC · no stop')
    expect(names(chart({ exits: [] }))[0]).toBe('Your entry · no stop')
    expect(labels(chart({ exits: [], trailing_stop: 500 }))).toEqual([
      'Your entry, long 0.12 BTC · no fixed stop',
      'Your liquidation',
    ])
  })

  it('names the side in every label in hedge mode', () => {
    const two = chart({ position_idx: 2, side: 'short', liq_price: 110_000 })
    expect(labels(two)).toEqual([
      'Short entry, short 0.12 BTC',
      'Short stop',
      'Short take profit 0.05 BTC',
      'Short liquidation',
    ])
    expect(names(two)).toEqual([
      'Short entry',
      'Short stop',
      'Short take profit',
      'Short liquidation',
    ])
    expect(positionLevels([chart({ side: 'short' })], options)[0]!.tone).toBe('bear')
  })

  it('asks for no liquidation level without a price, and says ≈ in cross margin', () => {
    expect(labels(chart({ liq_price: null }))).not.toContain('Your liquidation')
    expect(labels(chart(), { ...options, marginMode: 'cross' })).toContain('Your liquidation ≈')
  })

  it('greys everything when old and says since when', () => {
    const levels = positionLevels([chart()], old)
    expect(new Set(levels.map((l) => l.tone))).toEqual(new Set(['muted']))
    expect(levels[0]!.text).toBe(`Your entry, long 0.12 BTC · as of ${stampText(AT)}`)
    expect(levels.map((l) => l.short)).toEqual([
      'Your entry · old',
      'Your stop · old',
      'Take profit · old',
      'Liquidation · old',
    ])
  })
})

describe('positionSummary', () => {
  it('says what is drawn', () => {
    expect(positionSummary([chart()], options)).toBe(
      'Bybit position: long 0.12 BTC from 101,250.0, stop 98,000.0 for the whole position, ' +
        'take-profit 110,000.0 for 0.05 BTC, liquidation 91,420.0.',
    )
    expect(positionSummary([chart({ exits: [] })], old)).toBe(
      `Bybit position: long 0.12 BTC from 101,250.0, no stop, liquidation 91,420.0. As read ${stampText(AT)}: it may have changed.`,
    )
    expect(positionSummary([], options)).toBeNull()
  })
})

describe('describePositionHit', () => {
  const card = (p: ChartPosition, part: 'entry' | 'stop' | 'tp' | 'liq', o = options) =>
    describePositionHit(p, part, 0, { ...o, lastClose: 101_250 })

  it('says what a stop and a take-profit would make', () => {
    expect(card(chart(), 'stop')).toEqual([
      'Bybit position · Stop',
      '98,000.0 · closes the whole position',
      'About −390.00 USDT if it is hit, before fees',
      '−3.2% from the last close',
    ])
    expect(card(chart(), 'tp')[1]).toBe('110,000.0 · closes 0.05 BTC')
    expect(card(chart(), 'tp')[2]).toBe('About +437.50 USDT if it is hit, before fees')
  })

  it('closes only the rest behind a partial stop', () => {
    const p = chart({
      entry_price: 99_553.6,
      exits: [
        { kind: 'stop', price: 98_953.9, qty: 0.05, source: 'order' },
        { kind: 'stop', price: 98_454.1, qty: null, source: 'position' },
      ],
    })
    const at = (n: number) =>
      describePositionHit(p, 'stop', n, { ...options, lastClose: null }).slice(1)
    expect(at(0)).toEqual([
      '98,953.9 · closes 0.05 BTC',
      'About −29.99 USDT if it is hit, before fees',
    ])
    expect(at(1)).toEqual([
      '98,454.1 · closes the rest, 0.07 BTC',
      'About −76.97 USDT if it is hit, before fees',
    ])
    // Together what both stops lose.
    const both = 0.05 * (99_553.6 - 98_953.9) + 0.07 * (99_553.6 - 98_454.1)
    expect(both).toBeCloseTo(29.99 + 76.97, 1)
    expect(positionSummary([p], options)).toContain(
      'stop 98,953.9 for 0.05 BTC, stop 98,454.1 for the rest, 0.07 BTC',
    )
  })

  it('cuts a partial stop to what is left, and says when nothing is', () => {
    const p = chart({
      exits: [
        { kind: 'stop', price: 99_000, qty: 0.08, source: 'order' },
        { kind: 'stop', price: 98_500, qty: 0.08, source: 'order' },
        { kind: 'stop', price: 98_000, qty: null, source: 'position' },
      ],
    })
    const at = (n: number) =>
      describePositionHit(p, 'stop', n, { ...options, lastClose: null }).slice(1)
    expect(at(1)[0]).toBe('98,500.0 · closes the rest, 0.04 BTC')
    expect(at(2)).toEqual(['98,000.0 · the position is closed before it'])
  })

  it('turns the result around for a short, and names none for a coin that is not dollars', () => {
    const short = chart({
      side: 'short',
      exits: [{ kind: 'stop', price: 104_500, qty: null, source: 'position' }],
    })
    expect(card(short, 'stop')[2]).toBe('About −390.00 USDT if it is hit, before fees')
    expect(card(chart({ settle_coin: 'BTC' }), 'stop').join()).not.toContain('About')
  })

  it('describes the entry and the liquidation', () => {
    expect(positionWarnings(chart({ exits: [] }), 'entry', options)).toEqual([
      'No stop on this position.',
    ])
    expect(card(chart(), 'entry')).toContain('Long 0.12 BTC')
    expect(card(chart(), 'liq')).toContain('Reported by Bybit')
    expect(card(chart(), 'liq', { ...options, marginMode: 'cross' })).toContain(
      "Bybit's estimate: cross margin",
    )
    expect(positionWarnings(chart(), 'entry', old)).toEqual([`Read ${stampText(AT)}, old`])
  })

  it('is empty for a line that is gone', () => {
    expect(describePositionHit(chart(), 'stop', 3, { ...options, lastClose: null })).toEqual([])
    expect(card(chart({ liq_price: null }), 'liq')).toEqual([])
  })
})

describe('parsePositionHit', () => {
  it('reads the ids the levels have, and nothing else', () => {
    for (const line of positionLevels([chart({ position_idx: 1 })], options)) {
      expect(parsePositionHit(line.id)).toMatchObject({ symbol: 'BTCUSDT', idx: 1, n: 0 })
    }
    expect(parsePositionHit('pos:BTCUSDT:0:tp2')).toEqual({
      symbol: 'BTCUSDT',
      idx: 0,
      part: 'tp',
      n: 2,
    })
    expect(parsePositionHit('plan:1:entry')).toBeNull()
    expect(parsePositionHit(undefined)).toBeNull()
  })
})
