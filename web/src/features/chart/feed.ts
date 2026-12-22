import { withTail, type Bar } from '@/features/chart/candles'

export type FeedChange =
  | { kind: 'none' }
  | { kind: 'full'; keyChanged: boolean }
  | { kind: 'patch'; changed: number[]; appendedFrom: number | null; oldLength: number }

export interface CandleFeed {
  /** Merges `history` and `tail` and reports the smallest change to push to the series. */
  sync(key: string, history: readonly Bar[], tail: readonly Bar[]): FeedChange
  data(): readonly Bar[]
}

function same(a: Bar, b: Bar): boolean {
  return (
    a.open === b.open &&
    a.high === b.high &&
    a.low === b.low &&
    a.close === b.close &&
    a.volume === b.volume &&
    a.spike === b.spike
  )
}

/** Index of the bar with `time`, or -(insertion point) - 1. */
function search(data: readonly Bar[], time: number): number {
  let lo = 0
  let hi = data.length - 1
  while (lo <= hi) {
    const mid = (lo + hi) >> 1
    const t = data[mid]!.time
    if (t === time) return mid
    if (t < time) lo = mid + 1
    else hi = mid - 1
  }
  return -lo - 1
}

/**
 * Keeps the merged series data and works out what changed on each sync, so a stream tick updates
 * one point instead of reloading 50,000. A patch never removes bars: only a full sync does.
 */
export function createCandleFeed(): CandleFeed {
  let key: string | null = null
  let history: readonly Bar[] | null = null
  let data: Bar[] | readonly Bar[] = []
  // The array is ours to change in place (not TanStack's history array).
  let owned = false
  let tailRef: readonly Bar[] | null = null

  return {
    data: () => data,
    sync(nextKey, nextHistory, tail) {
      const full = (): FeedChange => {
        const keyChanged = nextKey !== key
        key = nextKey
        history = nextHistory
        tailRef = tail
        data = withTail(nextHistory, tail)
        owned = data !== nextHistory
        return { kind: 'full', keyChanged }
      }
      if (key === null || nextKey !== key || nextHistory !== history) return full()
      if (tail === tailRef) return { kind: 'none' }
      tailRef = tail

      const work = (owned ? data : data.slice()) as Bar[]
      owned = true
      const oldLength = work.length
      const changed: number[] = []
      let appendedFrom: number | null = null
      for (const bar of tail) {
        const at = search(work, bar.time)
        if (at >= 0) {
          if (same(work[at]!, bar)) continue
          work[at] = bar
          changed.push(at)
        } else if (-at - 1 === work.length) {
          if (appendedFrom === null) appendedFrom = work.length
          work.push(bar)
        } else {
          // An unknown time in the middle cannot be a point update.
          return full()
        }
      }
      if (changed.length === 0 && appendedFrom === null) return { kind: 'none' }
      data = work
      return { kind: 'patch', changed, appendedFrom, oldLength }
    },
  }
}
