import type { Bar } from '@/features/chart/candles'

/** Bars drawn before T, at most. */
export const REPLAY_WINDOW = 5000
/** `useReplayCandles` asks for older pages while fewer bars than this lie at or before T. */
export const REPLAY_MARGIN = 500
/** A step that adds more bars than this redraws the window instead of appending. */
export const MAX_APPEND = 64

const NONE: readonly Bar[] = []

/**
 * What one chart is given in replay. `history` keeps its reference while steps append to
 * `recent` (the controller then patches the tail); a new `history` makes it reload the window.
 */
export interface ReplayView {
  /** Where `history` starts in `source`. */
  start: number
  /** Where `history` ends in `source` (and `recent` starts). */
  baseEnd: number
  /** The time of the last bar shown, or null for none. */
  lastTime: number | null
  history: readonly Bar[]
  recent: readonly Bar[]
  source: readonly Bar[]
}

function lowerBound(bars: readonly Bar[], time: number): number {
  let lo = 0
  let hi = bars.length
  while (lo < hi) {
    const mid = (lo + hi) >> 1
    if (bars[mid]!.time < time) lo = mid + 1
    else hi = mid
  }
  return lo
}

function rebase(source: readonly Bar[], cut: number): ReplayView {
  if (cut === 0) {
    return { start: 0, baseEnd: 0, lastTime: null, history: [], recent: NONE, source }
  }
  const start = Math.max(0, cut - REPLAY_WINDOW)
  return {
    start,
    baseEnd: cut,
    lastTime: source[cut - 1]!.time,
    history: source.slice(start, cut),
    recent: NONE,
    source,
  }
}

/**
 * The next view of the first `cut` bars of `source`, given the one before. Stepping forward by a
 * few bars appends. Everything else rebuilds the window with a new `history`: the chart's feed
 * never removes a bar on a patch, so a backward step would leave the future on screen.
 */
export function nextReplayView(
  prev: ReplayView | null,
  source: readonly Bar[],
  cut: number,
): ReplayView {
  if (prev === null || cut === 0 || prev.history.length === 0) {
    if (prev && cut === 0 && prev.lastTime === null) {
      return prev.source === source ? prev : { ...prev, source }
    }
    return rebase(source, cut)
  }
  // The source changes when an older page loads or the recent poll lands: find the window again
  // by time (bars before T are closed, so they are the same bars).
  let start = prev.start
  if (source !== prev.source) {
    start = lowerBound(source, prev.history[0]!.time)
    if (source[start]?.time !== prev.history[0]!.time) return rebase(source, cut)
  }
  const baseEnd = start + prev.history.length
  const last = source[cut - 1]!.time
  const forward = cut >= baseEnd && prev.lastTime !== null && last >= prev.lastTime
  if (!forward || cut - baseEnd > MAX_APPEND) return rebase(source, cut)
  if (source === prev.source && last === prev.lastTime && cut - baseEnd === prev.recent.length) {
    return prev
  }
  return {
    start,
    baseEnd,
    lastTime: last,
    history: prev.history,
    recent: source.slice(baseEnd, cut),
    source,
  }
}
