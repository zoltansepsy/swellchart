import { describe, expect, it } from 'vitest'

import {
  applyHealth,
  DEFAULT_INSTRUMENT,
  delayText,
  instrumentLabel,
  instrumentName,
  pickInstrument,
  staleInstruments,
  venueLabel,
} from '@/features/instruments/instruments'
import { instruments, withStale } from '@/test/fixtures'

describe('labels', () => {
  it('names venues and instruments', () => {
    expect(venueLabel('binance')).toBe('Binance')
    expect(venueLabel('cme')).toBe('CME')
    expect(venueLabel('kraken')).toBe('Kraken')
    expect(instrumentLabel(instruments[0]!)).toBe('Binance spot')
    expect(instrumentLabel(instruments[1]!)).toBe('Bybit perp')
    expect(instrumentLabel(instruments[3]!)).toBe('CME continuous')
    expect(instrumentName(instruments[0]!)).toBe('BTCUSDT · Binance spot')
  })
})

describe('pickInstrument', () => {
  it('keeps the current one when it is watched', () => {
    expect(pickInstrument('ES@cme-continuous', instruments)).toBe('ES@cme-continuous')
  })
  it('falls back to the default, then to the first', () => {
    expect(pickInstrument(null, instruments)).toBe(DEFAULT_INSTRUMENT)
    expect(pickInstrument('GONE@x-spot', instruments)).toBe(DEFAULT_INSTRUMENT)
    expect(pickInstrument(null, instruments.slice(1))).toBe('BTCUSDT@bybit-perp')
  })
  it('leaves the current one alone when nothing is watched', () => {
    expect(pickInstrument('A@x-spot', [])).toBe('A@x-spot')
    expect(pickInstrument(null, [])).toBeNull()
  })
})

describe('feed status', () => {
  it('lists stale instruments in order', () => {
    expect(staleInstruments(undefined)).toEqual([])
    expect(staleInstruments(instruments)).toEqual([])
    const stale = withStale(['ES@cme-continuous', 'BTC@cme-continuous'])
    expect(staleInstruments(stale).map((i) => i.key)).toEqual([
      'BTC@cme-continuous',
      'ES@cme-continuous',
    ])
  })

  it('applyHealth replaces one instrument and leaves the rest', () => {
    const next = applyHealth(instruments, {
      instrument: 'ES@cme-continuous',
      status: 'stale',
      lastBarClose: '2026-12-21T13:00:00Z',
      since: null,
    })
    expect(next).not.toBe(instruments)
    expect(next.find((i) => i.key === 'ES@cme-continuous')).toMatchObject({
      feed_status: 'stale',
      last_bar_close: '2026-12-21T13:00:00Z',
    })
    expect(next[0]).toBe(instruments[0])
  })

  it('applyHealth returns the same array for an unknown key', () => {
    const change = { instrument: 'X@y-spot', status: 'live', lastBarClose: null, since: null }
    expect(applyHealth(instruments, change as never)).toBe(instruments)
  })
})

describe('delayText', () => {
  it('speaks of a delay from an hour up', () => {
    expect(delayText({ delay_seconds: null })).toBeNull()
    expect(delayText({})).toBeNull()
    expect(delayText({ delay_seconds: 3599 })).toBeNull()
    expect(delayText({ delay_seconds: 28_800 })).toBe('about 8 h')
  })
})
