import { describe, expect, it } from 'vitest'

import { priceStatus, type PriceInput } from '@/features/chart/bar/useStatus'
import { formatClock } from '@/lib/format'
import { instruments, withDelay, withStale } from '@/test/fixtures'

const at = (iso: string) => formatClock(iso)
const listed = '2026-12-21T09:00:00Z'
const input: PriceInput = {
  instrument: { ...instruments[0]!, last_bar_close: listed },
  market: 'Binance spot',
  replay: null,
  stream: 'live',
  reconnectingLong: false,
  streamed: null,
  candle: Date.parse('2026-12-21T00:00:00Z'),
  priced: true,
}

describe('the price row', () => {
  it.each([
    ['live', 'Binance spot, live', false, false],
    ['connecting', 'Connecting…', true, true],
    ['reconnecting', 'Reconnecting…', true, true],
    ['paused', 'Paused', true, true],
    ['unavailable', 'Closed bars', false, false],
  ] as const)('says %s', (stream, line, old, dated) => {
    const found = priceStatus({ ...input, stream })
    expect(found).toMatchObject({ line, old })
    expect(found.asOf).toBe(dated ? `as of ${at(listed)}` : null)
  })

  it('warns of a reconnecting stream only once it lasts', () => {
    expect(priceStatus({ ...input, stream: 'reconnecting' }).problems).toEqual([])
    const long = priceStatus({ ...input, stream: 'reconnecting', reconnectingLong: true })
    expect(long.problems.map((p) => p.text)).toEqual(['Prices are reconnecting'])
  })

  it('dates an old price by the last stream message, else by the later known time', () => {
    const heard = Date.parse('2026-12-21T12:34:00Z')
    const paused = { ...input, stream: 'paused' as const }
    expect(priceStatus({ ...paused, streamed: heard }).asOf).toBe(
      `as of ${at('2026-12-21T12:34:00Z')}`,
    )
    // The candle length does not move it: a candle that opened earlier changes nothing.
    for (const candle of [Date.parse('2026-12-21T08:00:00Z'), Date.parse('2026-12-21T00:00:00Z')])
      expect(priceStatus({ ...paused, candle }).asOf).toBe(`as of ${at(listed)}`)
    const newer = Date.parse('2026-12-21T09:15:00Z')
    expect(priceStatus({ ...paused, candle: newer }).asOf).toBe(
      `as of ${at('2026-12-21T09:15:00Z')}`,
    )
  })

  it('shows the worst trouble, and the warnings list every one', () => {
    const late = withDelay(['BTCUSDT@binance-spot'])[0]!
    const both = priceStatus({
      ...input,
      instrument: late,
      stream: 'reconnecting',
      reconnectingLong: true,
    })
    expect(both.line).toBe('Reconnecting…')
    expect(both.problems).toHaveLength(2)

    const stale = withStale(['BTCUSDT@binance-spot'])[0]!
    const lost = priceStatus({
      ...input,
      instrument: stale,
      stream: 'reconnecting',
      reconnectingLong: true,
    })
    expect(lost).toMatchObject({ kind: 'stale', line: 'no new price' })
    expect(lost.problems).toHaveLength(2)
  })

  it('calls nothing live without a price', () => {
    expect(priceStatus({ ...input, priced: false }).line).toBe('Binance spot')
  })
})
