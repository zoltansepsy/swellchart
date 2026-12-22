import type { Bar } from '@/features/chart/candles'

export interface LiveTailState {
  bars: readonly Bar[]
}
export type LiveTailAction = { type: 'kline'; bar: Bar } | { type: 'reset' }

export const EMPTY_TAIL: LiveTailState = { bars: [] }
const LIMIT = 50

function same(a: Bar, b: Bar): boolean {
  return (
    a.open === b.open &&
    a.high === b.high &&
    a.low === b.low &&
    a.close === b.close &&
    a.volume === b.volume
  )
}

/**
 * The last few stream bars, upserted by time: the forming bar is replaced on each tick, a new bar
 * is appended, a known older bar is corrected and an unknown older bar is ignored. An equal bar
 * returns the same state object, so nothing downstream re-feeds.
 */
export function liveTailReducer(
  state: LiveTailState,
  action: LiveTailAction,
  limit = LIMIT,
): LiveTailState {
  if (action.type === 'reset') return state.bars.length === 0 ? state : EMPTY_TAIL
  const { bar } = action
  const bars = state.bars
  const last = bars[bars.length - 1]
  if (!last || bar.time > last.time) return { bars: [...bars, bar].slice(-limit) }
  const at = bars.findIndex((b) => b.time === bar.time)
  if (at === -1) return state
  if (same(bars[at]!, bar)) return state
  const next = bars.slice()
  next[at] = bar
  return { bars: next }
}

export interface LiveTailStore {
  getSnapshot: () => LiveTailState
  subscribe: (listener: () => void) => () => void
  dispatch: (action: LiveTailAction) => void
}

export function createLiveTailStore(): LiveTailStore {
  let state = EMPTY_TAIL
  const listeners = new Set<() => void>()
  return {
    getSnapshot: () => state,
    subscribe(listener) {
      listeners.add(listener)
      return () => void listeners.delete(listener)
    },
    dispatch(action) {
      const next = liveTailReducer(state, action)
      if (next === state) return
      state = next
      for (const listener of [...listeners]) listener()
    },
  }
}
