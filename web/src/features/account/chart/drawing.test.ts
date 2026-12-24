import { describe, expect, it } from 'vitest'

import { stampText } from '@/features/account/text'
import { toChartPositions, type ChartPosition } from '@/features/account/queries'
import { position } from '@/test/accountFixtures'
import {
  describePositionHit,
  groupExits,
  parsePositionHit,
  positionDrawing,
  positionSummary,
  type DrawOptions,
} from './drawing'

const chart = (changes: Parameters<typeof position>[0] = {}): ChartPosition =>
  toChartPositions({ positions: [position(changes)] })[0]!

const options: DrawOptions = { asOf: null, marginMode: 'isolated', decimals: 1 }
const AT = '2026-12-23T09:50:00Z'
const old: DrawOptions = { ...options, asOf: AT }

const labels = (p: ChartPosition, o = options) => positionDrawing([p], o).lines.map((l) => l.label)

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

describe('positionDrawing', () => {
  it('draws entry, stop, take-profit and liquidation', () => {
    const { lines, tags } = positionDrawing([chart()], options)
    expect(lines.map((l) => [l.id, l.label, l.price, l.tone, l.dash, l.width])).toEqual([
      ['pos:BTCUSDT:0:entry0', 'Bybit long 0.12 BTC', 101_250, 'bull', [], 2],
      ['pos:BTCUSDT:0:stop0', 'Bybit stop', 98_000, 'invalidation', [10, 4], 2],
      ['pos:BTCUSDT:0:tp0', 'Bybit TP 0.05 BTC', 110_000, 'target', [10, 4], 2],
      ['pos:BTCUSDT:0:liq0', 'Bybit liq', 91_420, 'invalidation', [2, 3], 1],
    ])
    expect(tags.map((t) => [t.label, t.price, t.priority])).toEqual([
      ['Bybit', 101_250, 15],
      ['Bybit stop', 98_000, 15],
      ['Bybit TP', 110_000, 15],
      ['Bybit liq', 91_420, 15],
    ])
  })

  it('names partial sizes, merges exits at one shown price', () => {
    const p = chart({
      exits: [
        { kind: 'stop', price: 99_000, qty: 0.05, source: 'order' },
        { kind: 'stop', price: 98_000, qty: 0.03, source: 'order' },
        { kind: 'take_profit', price: 110_000.01, qty: 0.05, source: 'order' },
        { kind: 'take_profit', price: 110_000.02, qty: 0.02, source: 'order' },
        { kind: 'take_profit', price: 120_000, qty: 0.05, source: 'order' },
      ],
    })
    expect(labels(p)).toEqual([
      'Bybit long 0.12 BTC',
      'Bybit stop 0.05 BTC',
      'Bybit stop 0.03 BTC',
      'Bybit TP 0.07 BTC',
      'Bybit TP 0.05 BTC',
      'Bybit liq',
    ])
    expect(positionDrawing([p], options).tags.map((t) => t.price)).toContain(99_000)
  })

  it('tags the stop reached first, not the one nearest the entry', () => {
    // A long with its stops in profit: the price comes down to 110,000 first.
    const p = chart({
      entry_price: 100_000,
      exits: [
        { kind: 'stop', price: 110_000, qty: 0.05, source: 'order' },
        { kind: 'stop', price: 105_000, qty: null, source: 'position' },
      ],
    })
    const tag = positionDrawing([p], options).tags.find((t) => t.label === 'Bybit stop')
    expect(tag?.price).toBe(110_000)
  })

  it('says on the entry that the stops close only part', () => {
    const p = chart({
      stop_covers_all: false,
      exits: [{ kind: 'stop', price: 98_000, qty: 0.05, source: 'order' }],
    })
    expect(labels(p)[0]).toBe('Bybit long 0.12 BTC · stop for part')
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
    expect(labels(chart({ exits: [] }))[0]).toBe('Bybit long 0.12 BTC · no stop')
    expect(labels(chart({ exits: [], trailing_stop: 500 }))).toEqual([
      'Bybit long 0.12 BTC · no fixed stop',
      'Bybit liq',
    ])
  })

  it('names the side in every label in hedge mode', () => {
    expect(labels(chart({ position_idx: 2, side: 'short', liq_price: 110_000 }))).toEqual([
      'Bybit short 0.12 BTC',
      'Bybit short stop',
      'Bybit short TP 0.05 BTC',
      'Bybit short liq',
    ])
    const two = chart({ position_idx: 2, side: 'short', liq_price: 110_000 })
    expect(positionDrawing([two], options).tags.map((t) => t.label)).toEqual([
      'Short',
      'Short stop',
      'Short TP',
      'Short liq',
    ])
    expect(positionDrawing([chart({ side: 'short' })], options).lines[0]!.tone).toBe('bear')
  })

  it('draws no liquidation line without a price, and ≈ in cross margin', () => {
    expect(labels(chart({ liq_price: null }))).not.toContain('Bybit liq')
    expect(labels(chart(), { ...options, marginMode: 'cross' })).toContain('Bybit liq ≈')
  })

  it('greys everything when old and says since when', () => {
    const { lines, tags } = positionDrawing([chart()], old)
    expect(new Set(lines.map((l) => l.tone))).toEqual(new Set(['muted']))
    expect(new Set(tags.map((t) => t.tone))).toEqual(new Set(['muted']))
    expect(lines[0]!.label).toBe(`Bybit long 0.12 BTC · as of ${stampText(AT)}`)
    expect(lines[1]!.label).toBe('Bybit stop · old')
    expect(tags.map((t) => t.label)).toEqual(['Bybit (old)', 'Bybit stop', 'Bybit TP', 'Bybit liq'])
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
    expect(card(chart({ exits: [] }), 'entry')).toContain('No stop on this position.')
    expect(card(chart(), 'entry')).toContain('Long 0.12 BTC')
    expect(card(chart(), 'liq')).toContain('Reported by Bybit')
    expect(card(chart(), 'liq', { ...options, marginMode: 'cross' })).toContain(
      "Bybit's estimate: cross margin",
    )
    expect(card(chart(), 'entry', old).at(-1)).toBe(`Read ${stampText(AT)}, old`)
  })

  it('is empty for a line that is gone', () => {
    expect(describePositionHit(chart(), 'stop', 3, { ...options, lastClose: null })).toEqual([])
    expect(card(chart({ liq_price: null }), 'liq')).toEqual([])
  })
})

describe('parsePositionHit', () => {
  it('reads the ids the lines have, and nothing else', () => {
    for (const line of positionDrawing([chart({ position_idx: 1 })], options).lines) {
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
