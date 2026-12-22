import { describe, expect, it } from 'vitest'

import { TF_SECONDS } from '@/features/chart/candles'
import {
  MAX_APPEND,
  REPLAY_WINDOW,
  nextReplayView,
  type ReplayView,
} from '@/features/mtf/replay/replayFeed'
import { cutIndex } from '@/features/mtf/replay/domain'
import { fixtureBars } from '@/test/candles'

const source = fixtureBars({ count: 8000, tf: '1h' })
const closeOf = (i: number) => source[i]!.time + TF_SECONDS['1h']
/** The bars at or before `i`'s close: the cut of a replay at bar i. */
const cutAt = (i: number) => cutIndex(source, '1h', closeOf(i))

const shown = (v: ReplayView) => [...v.history, ...v.recent]

describe('nextReplayView', () => {
  it('shows nothing for cut 0', () => {
    const v = nextReplayView(null, source, 0)
    expect(shown(v)).toEqual([])
    expect(v.lastTime).toBeNull()
  })

  it('appends a step forward: the history reference stays, recent grows', () => {
    const first = nextReplayView(null, source, cutAt(3000))
    const second = nextReplayView(first, source, cutAt(3001))
    expect(second.history).toBe(first.history)
    expect(second.recent).toHaveLength(1)
    const third = nextReplayView(second, source, cutAt(3003))
    expect(third.history).toBe(first.history)
    expect(third.recent).toHaveLength(3)
    expect(shown(third).at(-1)).toBe(source[3003])
  })

  it('rebases after MAX_APPEND bars, and for a bigger jump forward', () => {
    const first = nextReplayView(null, source, cutAt(3000))
    expect(nextReplayView(first, source, first.baseEnd + MAX_APPEND).history).toBe(first.history)
    expect(nextReplayView(first, source, first.baseEnd + MAX_APPEND + 1).history).not.toBe(
      first.history,
    )
  })

  it('gives a new history on every backward step, with no bar after the cut', () => {
    let view = nextReplayView(null, source, cutAt(4000))
    for (const i of [3999, 3998, 3990, 2000, 10]) {
      const before = view
      view = nextReplayView(view, source, cutAt(i))
      expect(view.history).not.toBe(before.history)
      expect(shown(view).at(-1)!.time).toBe(source[cutAt(i) - 1]!.time)
      expect(shown(view).every((b) => b.time + 3600 <= closeOf(i))).toBe(true)
    }
  })

  it('also rebases when stepping back to the same bar after appends', () => {
    const first = nextReplayView(null, source, cutAt(3000))
    const ahead = nextReplayView(first, source, cutAt(3005))
    const back = nextReplayView(ahead, source, cutAt(3001))
    expect(back.history).not.toBe(ahead.history)
    expect(shown(back).at(-1)).toBe(source[3001])
  })

  it('re-anchors by time when older bars are prepended, and still appends', () => {
    const older = fixtureBars({ count: 8000 + 500, tf: '1h' })
    const first = nextReplayView(null, source, cutAt(3000))
    const prepended = nextReplayView(first, older, cutIndex(older, '1h', closeOf(3001)))
    expect(prepended.history).toBe(first.history)
    expect(prepended.recent).toHaveLength(1)
    expect(prepended.recent[0]!.time).toBe(source[3001]!.time)
  })

  it('caps the window at 5,000 bars before T', () => {
    const v = nextReplayView(null, source, cutAt(7000))
    expect(v.history).toHaveLength(REPLAY_WINDOW)
    expect(v.history.at(-1)).toBe(source[7000])
  })

  it('returns the same view when nothing changed', () => {
    const first = nextReplayView(null, source, cutAt(3000))
    expect(nextReplayView(first, source, cutAt(3000))).toBe(first)
  })
})
