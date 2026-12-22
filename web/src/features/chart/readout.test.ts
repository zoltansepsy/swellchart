import type { UTCTimestamp } from 'lightweight-charts'
import { describe, expect, it } from 'vitest'

import type { Bar } from '@/features/chart/candles'
import {
  barReadout,
  describeBar,
  distancePct,
  nearestLevel,
  streamStatusLabel,
} from '@/features/chart/readout'

const bar = (time: number, close: number, spike = false): Bar => ({
  time: time as UTCTimestamp,
  open: 100,
  high: 110,
  low: 95,
  close,
  volume: 1234,
  spike,
})
const DAY = Date.UTC(2026, 11, 21) / 1000

describe('barReadout', () => {
  it('measures the change against the previous close', () => {
    const bars = [bar(DAY - 86400, 100), bar(DAY, 105)]
    expect(barReadout(bars, 1)?.changePct).toBeCloseTo(5)
    expect(barReadout(bars, 0)?.changePct).toBeNull()
    expect(barReadout(bars, 2)).toBeNull()
  })
})

describe('distancePct and nearestLevel', () => {
  it('signs the distance', () => {
    expect(distancePct(110, 100)).toBeCloseTo(10)
    expect(distancePct(90, 100)).toBeCloseTo(-10)
  })
  it('finds the closest level, or null', () => {
    expect(nearestLevel([{ price: 90 }, { price: 103 }, { price: 200 }], 100)).toEqual({
      price: 103,
    })
    expect(nearestLevel([], 100)).toBeNull()
  })
})

describe('describeBar', () => {
  it('words the bar with the instrument decimals', () => {
    const text = describeBar(bar(DAY, 105), 100, 2, '1d')
    expect(text).toBe(
      '21 Dec 2026: open 100.00, high 110.00, low 95.00, close 105.00, up 5.00%, volume 1.2K.',
    )
  })
  it('uses zero decimals for CME BTC and handles down, unchanged, no previous and spikes', () => {
    expect(describeBar(bar(DAY, 99.4), 100, 0, '1d')).toContain('close 99, down 0.60%')
    expect(describeBar(bar(DAY, 100), 100, 0, '1d')).toContain('unchanged')
    expect(describeBar(bar(DAY, 100), null, 0, '1d')).not.toContain('up')
    expect(describeBar(bar(DAY, 100, true), null, 0, '1d')).toContain('flagged as a spike')
  })
  it('shows intraday times in the given zone', () => {
    expect(describeBar(bar(DAY + 14 * 3600, 100), null, 0, '1h', 'Europe/Budapest')).toMatch(
      /^21 Dec 2026 15:00:/,
    )
  })
})

describe('streamStatusLabel', () => {
  it('covers every combination', () => {
    expect(streamStatusLabel({ stream: 'live', feedStale: false })).toBe('Live')
    expect(streamStatusLabel({ stream: 'connecting', feedStale: false })).toBe('Connecting…')
    expect(streamStatusLabel({ stream: 'reconnecting', feedStale: false })).toBe('Reconnecting…')
    expect(streamStatusLabel({ stream: 'paused', feedStale: false })).toBe('Paused')
    expect(streamStatusLabel({ stream: 'unavailable', feedStale: false })).toBe('Closed bars')
    for (const stream of ['live', 'connecting', 'reconnecting', 'paused', 'unavailable'] as const) {
      expect(streamStatusLabel({ stream, feedStale: true })).toBe('Stale')
    }
  })
})
