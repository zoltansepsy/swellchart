import type { UTCTimestamp } from 'lightweight-charts'
import { describe, expect, it } from 'vitest'

import type { Bar } from '@/features/chart/candles'
import { createCandleFeed } from '@/features/chart/feed'

const bar = (time: number, close = 1): Bar => ({
  time: time as UTCTimestamp,
  open: 1,
  high: 2,
  low: 0.5,
  close,
  volume: 1,
  spike: false,
})
const history = [bar(10), bar(20), bar(30)]

describe('createCandleFeed', () => {
  it('starts with a full sync', () => {
    const feed = createCandleFeed()
    expect(feed.sync('k', history, [])).toEqual({ kind: 'full', keyChanged: true })
    expect(feed.data()).toBe(history)
  })

  it('reports none for the same inputs and for equal tail bars', () => {
    const feed = createCandleFeed()
    const tail = [bar(30)]
    feed.sync('k', history, tail)
    expect(feed.sync('k', history, tail)).toEqual({ kind: 'none' })
    expect(feed.sync('k', history, [bar(30)])).toEqual({ kind: 'none' })
  })

  it('patches a changed last bar', () => {
    const feed = createCandleFeed()
    feed.sync('k', history, [])
    expect(feed.sync('k', history, [bar(30, 5)])).toEqual({
      kind: 'patch',
      changed: [2],
      appendedFrom: null,
      oldLength: 3,
    })
    expect(feed.data().at(-1)!.close).toBe(5)
  })

  it('patches an appended bar', () => {
    const feed = createCandleFeed()
    feed.sync('k', history, [])
    expect(feed.sync('k', history, [bar(30), bar(40)])).toEqual({
      kind: 'patch',
      changed: [],
      appendedFrom: 3,
      oldLength: 3,
    })
    expect(feed.data()).toHaveLength(4)
  })

  it('patches a revised older bar', () => {
    const feed = createCandleFeed()
    feed.sync('k', history, [])
    expect(feed.sync('k', history, [bar(20, 9)])).toMatchObject({ kind: 'patch', changed: [1] })
  })

  it('goes full for an unknown time in the middle', () => {
    const feed = createCandleFeed()
    feed.sync('k', history, [])
    expect(feed.sync('k', history, [bar(25)])).toEqual({ kind: 'full', keyChanged: false })
    expect(feed.data().map((b) => b.time)).toEqual([10, 20, 25])
  })

  it('goes full for a new history or key, and keyChanged only for the key', () => {
    const feed = createCandleFeed()
    feed.sync('k', history, [])
    expect(feed.sync('k', [bar(5), ...history], [])).toEqual({ kind: 'full', keyChanged: false })
    expect(feed.sync('other', history, [])).toEqual({ kind: 'full', keyChanged: true })
  })

  it('never drops bars in a patch', () => {
    const feed = createCandleFeed()
    feed.sync('k', history, [bar(30)])
    feed.sync('k', history, [bar(40)])
    expect(feed.data().map((b) => b.time)).toEqual([10, 20, 30, 40])
  })
})
