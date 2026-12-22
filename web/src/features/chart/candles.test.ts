import type { UTCTimestamp } from 'lightweight-charts'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import {
  fetchCandleChunk,
  mergePages,
  toBar,
  withLiveBars,
  withTail,
  type Bar,
  type CandleChunk,
} from '@/features/chart/candles'
import { api } from '@/lib/api'
import { fixtureBars, fixtureCandles } from '@/test/candles'

vi.mock('@/lib/api', () => ({ api: vi.fn() }))

const bar = (time: number, close = 1): Bar => ({
  time: time as UTCTimestamp,
  open: close,
  high: close,
  low: close,
  close,
  volume: 1,
  spike: false,
})
const chunk = (...times: number[]): CandleChunk => ({
  bars: times.map((t) => bar(t)),
  hasMore: true,
  oldestTs: null,
})

describe('toBar', () => {
  it('turns the ISO open time into seconds', () => {
    const b = toBar({
      ts_open: '2026-12-21T00:00:00Z',
      o: 1,
      h: 2,
      l: 0.5,
      c: 1.5,
      v: 10,
      contract_symbol: null,
      is_spike: true,
    })
    expect(b).toEqual({
      time: 1797811200,
      open: 1,
      high: 2,
      low: 0.5,
      close: 1.5,
      volume: 10,
      spike: true,
    })
  })
})

describe('mergePages', () => {
  it('puts the oldest page first and drops duplicates at the boundary', () => {
    const merged = mergePages([chunk(30, 40, 50), chunk(10, 20, 30)])
    expect(merged.map((b) => b.time)).toEqual([10, 20, 30, 40, 50])
  })
  it('is empty without pages', () => expect(mergePages([])).toEqual([]))
})

describe('withTail', () => {
  it('lets the tail override history from its first time', () => {
    const history = [bar(10), bar(20), bar(30, 1)]
    const tail = [bar(30, 2), bar(40)]
    expect(withTail(history, tail).map((b) => [b.time, b.close])).toEqual([
      [10, 1],
      [20, 1],
      [30, 2],
      [40, 1],
    ])
  })
  it('returns the same array for an empty tail', () => {
    const history = [bar(10)]
    expect(withTail(history, [])).toBe(history)
  })
})

describe('withLiveBars', () => {
  it('keeps stored bars on equal times and appends newer live bars', () => {
    const out = withLiveBars([bar(10, 1), bar(20, 1)], [bar(20, 9), bar(30, 9)])
    expect(out.map((b) => [b.time, b.close])).toEqual([
      [10, 1],
      [20, 1],
      [30, 9],
    ])
  })
})

describe('fetchCandleChunk', () => {
  beforeEach(() => vi.mocked(api).mockReset())

  it('builds the URL with and without end', async () => {
    const candles = fixtureCandles({ count: 3, tf: '1d' })
    vi.mocked(api).mockResolvedValue({ instrument: 'x', tf: '1d', candles, has_more: true })
    const signal = new AbortController().signal
    const first = await fetchCandleChunk('BTCUSDT@binance-spot', '1d', { limit: 1000 }, signal)
    expect(api).toHaveBeenLastCalledWith(
      '/candles?instrument=BTCUSDT%40binance-spot&tf=1d&limit=1000',
      { signal },
    )
    expect(first.bars).toHaveLength(3)
    expect(first.hasMore).toBe(true)
    expect(first.oldestTs).toBe(candles[0]!.ts_open)
    await fetchCandleChunk('a', '1h', { limit: 5000, end: '2026-01-01T00:00:00Z' })
    const url = vi.mocked(api).mock.calls.at(-1)![0]
    expect(url).toContain('limit=5000')
    expect(url).toContain('end=2026-01-01T00%3A00%3A00Z')
  })
})

describe('fixtureBars', () => {
  it('is deterministic and on the grid', () => {
    const a = fixtureBars({ count: 50, tf: '4h' })
    expect(a).toEqual(fixtureBars({ count: 50, tf: '4h' }))
    expect(a[1]!.time - a[0]!.time).toBe(14_400)
    expect(a.at(-1)!.time).toBeLessThan(Date.parse('2026-12-21T00:00:00Z') / 1000)
  })
})
