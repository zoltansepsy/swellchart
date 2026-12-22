import type { UTCTimestamp } from 'lightweight-charts'
import { describe, expect, it, vi } from 'vitest'

import type { Bar } from '@/features/chart/candles'
import { createLiveTailStore, EMPTY_TAIL, liveTailReducer } from '@/features/prices/liveTail'

const bar = (time: number, close = 1): Bar => ({
  time: time as UTCTimestamp,
  open: 1,
  high: 2,
  low: 0.5,
  close,
  volume: 1,
  spike: false,
})
const kline = (b: Bar) => ({ type: 'kline' as const, bar: b })

describe('liveTailReducer', () => {
  it('appends a newer bar', () => {
    const s = liveTailReducer(liveTailReducer(EMPTY_TAIL, kline(bar(10))), kline(bar(20)))
    expect(s.bars.map((b) => b.time)).toEqual([10, 20])
  })

  it('replaces the last bar on an equal time', () => {
    const s = liveTailReducer(liveTailReducer(EMPTY_TAIL, kline(bar(10))), kline(bar(10, 5)))
    expect(s.bars).toHaveLength(1)
    expect(s.bars[0]!.close).toBe(5)
  })

  it('replaces an existing older bar and ignores an unknown older one', () => {
    let s = liveTailReducer(EMPTY_TAIL, kline(bar(10)))
    s = liveTailReducer(s, kline(bar(30)))
    s = liveTailReducer(s, kline(bar(10, 7)))
    expect(s.bars[0]!.close).toBe(7)
    expect(liveTailReducer(s, kline(bar(20)))).toBe(s)
    expect(liveTailReducer(s, kline(bar(5)))).toBe(s)
  })

  it('keeps at most the limit', () => {
    let s = EMPTY_TAIL
    for (let i = 1; i <= 60; i++) s = liveTailReducer(s, kline(bar(i)))
    expect(s.bars).toHaveLength(50)
    expect(s.bars[0]!.time).toBe(11)
  })

  it('returns the same state for an equal bar', () => {
    const s = liveTailReducer(EMPTY_TAIL, kline(bar(10)))
    expect(liveTailReducer(s, kline(bar(10)))).toBe(s)
  })

  it('resets', () => {
    const s = liveTailReducer(EMPTY_TAIL, kline(bar(10)))
    expect(liveTailReducer(s, { type: 'reset' })).toBe(EMPTY_TAIL)
    expect(liveTailReducer(EMPTY_TAIL, { type: 'reset' })).toBe(EMPTY_TAIL)
  })
})

describe('createLiveTailStore', () => {
  it('notifies only on change and unsubscribes', () => {
    const store = createLiveTailStore()
    const listener = vi.fn()
    const off = store.subscribe(listener)
    store.dispatch(kline(bar(10)))
    store.dispatch(kline(bar(10)))
    expect(listener).toHaveBeenCalledTimes(1)
    expect(store.getSnapshot().bars).toHaveLength(1)
    off()
    store.dispatch(kline(bar(20)))
    expect(listener).toHaveBeenCalledTimes(1)
  })
})
